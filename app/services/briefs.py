"""Assemble a weekly executive brief from cached, cited signals."""

from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
import re
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.models.discovery import Company, Source, utc_now
from app.models.intelligence import Action, Brief, Signal

CATEGORY_SECTIONS = {"Customers": "Customer Signals", "Competitors": "Competitor Intelligence",
                     "Market": "Market Intelligence", "Internal": "Internal Business Intelligence"}


def _priority(urgency: int) -> str:
    if urgency >= 75:
        return "High"
    return "Medium" if urgency >= 40 else "Low"


def _plain(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]<>#+!|~])", r"\\\1", " ".join(value.split()))


def _link(url: str, label: str) -> str:
    if not url.startswith(("https://", "http://")):
        return "Internal upload"
    target = url.replace("<", "%3C").replace(">", "%3E")
    return f"[{label}](<{target}>)"


def _section(lines: list[str], title: str, entries: list[str], coverage_incomplete: bool) -> None:
    lines.extend(["", f"## {title}", ""])
    if entries:
        lines.extend(entries)
    elif coverage_incomplete:
        lines.append("No meaningful development identified in available evidence. Coverage was incomplete.")
    else:
        lines.append("No meaningful development identified in monitored evidence.")


def build_brief(engine: Engine, company_id: int, timezone: str, coverage_note: str | None,
                now: datetime | None = None, *, reviewed_signal_ids: set[int] | None = None) -> int:
    now = now or datetime.now(UTC)
    zone = ZoneInfo(timezone)
    today = now.astimezone(zone).date()
    week = today - timedelta(days=today.weekday())
    since = week - timedelta(days=7)
    lower = datetime.combine(since, time.min, zone).astimezone(UTC).isoformat(timespec="seconds")
    upper = now.astimezone(UTC).isoformat(timespec="seconds")

    with Session(engine) as session, session.begin():
        # Serialize the brief snapshot with source decisions and other brief writers.
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        company = session.get(Company, company_id)
        effective_date = func.coalesce(Signal.event_date, Signal.published_at)
        query = select(Signal, Source).join(Source, Source.id == Signal.source_id).where(
            Signal.company_id == company_id, Source.status == "approved", Signal.discovered_at.between(lower, upper),
        )
        if reviewed_signal_ids is None:
            query = query.where(effective_date.is_(None) | effective_date.between(since, today))
        else:
            # A reviewer can include standing guidance observed this week, keeping its original publication date.
            query = query.where(Signal.id.in_(reviewed_signal_ids))
        ranked = list(session.execute(query.order_by(Signal.rank_score.desc(), Signal.id)))
        approved_categories = set(session.scalars(select(Source.category).where(
            Source.company_id == company_id, Source.status == "approved").distinct()))
        coverage_incomplete = coverage_note is not None or not approved_categories
        if coverage_incomplete and not coverage_note:
            coverage_note = "No approved sources were configured."

        included = {category: [(signal, source) for signal, source in ranked if signal.category == category][:3]
                    for category in CATEGORY_SECTIONS}
        summary = [signal for signal, _ in ranked[:5]]
        opportunities = [signal for signal, _ in ranked if signal.type == "opportunity"][:3]
        threats = [signal for signal, _ in ranked if signal.type == "threat"][:3]
        recommended = sorted({signal.id: signal for signal in summary[:3] + opportunities}.values(),
                             key=lambda signal: (-signal.urgency, -signal.rank_score, signal.id))
        watch = [signal for signal, _ in ranked if signal.type == "neutral" or signal.verification_status == "UNVERIFIED"][:3]
        referenced = {signal.id for items in included.values() for signal, _ in items}
        referenced.update(signal.id for signal in summary + opportunities + threats + recommended + watch)
        cited = [(signal, source) for signal, source in ranked if signal.id in referenced]
        references = {signal.id: f"S{number}" for number, (signal, _) in enumerate(cited, 1)}

        def ref(signal: Signal) -> str:
            return f"[{references[signal.id]}]"

        lines = [f"# Monday Morning Brief — {_plain(company.name)}", "",
                 f"Week of **{week}** · Evidence window: {since} through {today} ({timezone})."]
        if coverage_note:
            lines.extend(["", f"**Coverage:** {_plain(coverage_note)}"])
        _section(lines, "Executive Summary", [
            f"- **{_plain(signal.title)}** · {signal.verification_status} · {ref(signal)} — "
            f"**INTERPRETATION:** {_plain(signal.why_it_matters)}"
            for signal in summary
        ], coverage_incomplete)
        for category, heading in CATEGORY_SECTIONS.items():
            entries = [
                f"- **{_plain(signal.title)}** {ref(signal)} · {signal.event_date or signal.published_at or 'Date unknown'}"
                f" — **{signal.verification_status}:** “{_plain(signal.what_happened)}” "
                f"**INTERPRETATION:** {_plain(signal.why_it_matters)}"
                for signal, _ in included[category]
            ]
            if category not in approved_categories:
                entries = ["No approved sources in this category."]
            _section(lines, heading, entries, coverage_incomplete)
        _section(lines, "Opportunities Identified", [
            f"- **{_priority(signal.urgency)} priority · {_plain(signal.title)}** {ref(signal)} — "
            f"**Evidence ({signal.verification_status}):** “{_plain(signal.evidence_snippet)}” "
            f"**Potential impact:** {_plain(signal.why_it_matters)} ({signal.impact}/100). "
            f"**Next step:** {_plain(signal.suggested_action)}"
            for signal in opportunities
        ], coverage_incomplete)
        if 0 < len(opportunities) < 3:
            lines.append(f"\nAvailable evidence supported {len(opportunities)} of the 3 target opportunities.")
        _section(lines, "Risks & Threats", [
            f"- **{_plain(signal.title)}** {ref(signal)} · Urgency {signal.urgency}/100 — "
            f"**Potential impact:** {_plain(signal.why_it_matters)}"
            for signal in threats
        ], coverage_incomplete)

        brief = session.scalar(select(Brief).where(Brief.company_id == company_id, Brief.week == week))
        if not brief:
            brief = Brief(company_id=company_id, week=week, markdown="")
            session.add(brief)
            session.flush()
        action_lines = []
        for signal in recommended:
            priority = _priority(signal.urgency)
            session.execute(insert(Action).values(brief_id=brief.id, signal_id=signal.id, action=signal.suggested_action,
                            owner=signal.suggested_owner, priority=priority, reason=signal.why_it_matters)
                            .on_conflict_do_nothing(index_elements=[Action.brief_id, Action.signal_id]))
            action_lines.append(f"- **{priority} · {_plain(signal.suggested_owner)}:** {_plain(signal.suggested_action)} "
                                f"{ref(signal)} — {_plain(signal.why_it_matters)}")
        _section(lines, "Recommended Actions for This Week", action_lines, coverage_incomplete)
        _section(lines, "What We Should Watch", [
            f"- **{_plain(signal.title)}** {ref(signal)} · {signal.verification_status} — "
            f"**Why monitor:** {_plain(signal.why_it_matters)} "
            f"**Next check:** {_plain(signal.suggested_action)}"
            for signal in watch
        ], coverage_incomplete)

        appendix = []
        for signal, source in cited:
            link = _link(signal.source_url, "Item link")
            if signal.verification_status == "UNVERIFIED" and source.url != signal.source_url:
                link += f" · {_link(source.url, 'Feed evidence')}"
            appendix.append(f"- **{references[signal.id]} — {_plain(signal.title)}** · "
                            f"Source: {_plain(source.publisher or source.title)} · {link} · "
                            f"Published: {signal.published_at or 'unknown'} · First observed: {signal.discovered_at} · "
                            f"{signal.verification_status} · Evidence strength: {signal.evidence_strength}/100 · "
                            f"“{_plain(signal.evidence_snippet)}”")
        _section(lines, "Source Appendix", appendix, coverage_incomplete)
        brief.markdown = "\n".join(lines) + "\n"
        brief.updated_at = utc_now()
        return brief.id


def brief_pdf(markdown: str) -> bytes:
    """Render the generated brief with clickable citations and automatic page breaks."""
    buffer = BytesIO()
    styles = getSampleStyleSheet()
    story = []
    link_pattern = re.compile(r"(?<!\\)\[([^\]\n]+)\]\(<(https?://[^>\s]+)>\)")

    def pdf_text(value: str) -> str:
        value = re.sub(r"(?<!\\)\*\*", "", value)
        return escape(re.sub(r"\\([\\`*_{}\[\]<>#+!|~])", r"\1", value))

    for line in markdown.splitlines():
        if not line:
            story.append(Spacer(1, 5))
            continue
        heading, text = ("Title", line[2:]) if line.startswith("# ") else (
            ("Heading2", line[3:]) if line.startswith("## ") else ("BodyText", line))
        pieces = []
        offset = 0
        for match in link_pattern.finditer(text):
            pieces.append(pdf_text(text[offset:match.start()]))
            url = escape(match[2], {'"': '&quot;'})
            pieces.append(f'<link href="{url}" color="#155398">{escape(match[1])}</link>')
            offset = match.end()
        pieces.append(pdf_text(text[offset:]))
        story.append(Paragraph("".join(pieces), styles[heading]))
    SimpleDocTemplate(buffer, pagesize=A4, title="Monday Morning Brief", author="Signal Stack").build(story)
    return buffer.getvalue()
