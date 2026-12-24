"""Which retrieved documents a mission report really used (ORBIT Agents).

A mission hands the model its documents as excerpts numbered by the server
([1], [2]… - missions._excerpt), and the model cites them by that number. So
a reference in the report points to exactly one retrieved excerpt. Three
kinds of source come out of it, never mixed up:

- consulted: retrieved by the search (kept for the record and the audit),
  never cited by the report;
- cited_unverified: cited, but no passage citing it is backed by its text;
- verified: at least one passage citing it is backed by that document's own
  text, checked by the chat's verifier (grounding.verify_answer) with the
  document ALONE as evidence and without its title - naming a document is
  not using it.

A reference to a number the mission never handed out is reported as unknown.
"""
import re

from app.agent.grounding import Evidence, verify_answer

VERIFIED = "verified"
CITED_UNVERIFIED = "cited_unverified"
CONSULTED = "consulted"

# "[2]", "[2, 3]", "[2; 3]" - the numbering the mission prompt asks for.
_REFERENCES = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")
# A heading or a horizontal rule ends the passage a citation belongs to.
_SECTION_BREAK = re.compile(r"^\s*(?:#{1,6}\s|(?:[-*_]\s*){3,}$)")
EXCERPT_CHARS = 1200  # what the model was shown of each excerpt (missions._excerpt)


def _numbers(line: str) -> set[int]:
    return {int(n) for group in _REFERENCES.findall(line) for n in re.split(r"\s*[,;]\s*", group)}


def cited_passages(report: str) -> dict[int, list[str]]:
    """Reference number -> the passages of the report citing it: the citing
    line plus the lines under it (a list introduced by "selon [2] :"), up to
    the next heading, rule or citing line."""
    lines = report.splitlines()
    passages: dict[int, list[str]] = {}
    for i, line in enumerate(lines):
        numbers = _numbers(line)
        if not numbers:
            continue
        block = [line]
        for following in lines[i + 1:]:
            if _SECTION_BREAK.match(following) or _numbers(following):
                break
            block.append(following)
        for number in numbers:
            passages.setdefault(number, []).append("\n".join(block))
    return passages


def classify_sources(report: str, items: list[dict], *, question: str) -> tuple[list[dict], dict]:
    """Every retrieved excerpt, in its original numbering, with its kind; and
    a summary for the mission's completion event."""
    passages = cited_passages(report)
    sources: list[dict] = []
    for number, item in enumerate(items, 1):
        status = CONSULTED
        if number in passages:
            status = CITED_UNVERIFIED
            key = str(item.get("document_id") or f"ref-{number}")
            evidence = Evidence()
            evidence.add(str(item.get("excerpt") or "")[:EXCERPT_CHARS], document_id=key)
            # the "[n]" markers are our own markup, not claims: the verifier
            # would read "[12]" as an unbacked number and drop the line
            if any(verify_answer(_REFERENCES.sub(" ", passage), evidence, {key: {"ref": number}},
                                 question=question).sources
                   for passage in passages[number]):
                status = VERIFIED
        sources.append({
            "ref": number,
            "title": item.get("title"),
            "document_id": str(item["document_id"]) if item.get("document_id") else None,
            "page": item.get("page"),
            "relative_path": item.get("relative_path"),
            "status": status,
        })
    summary = {
        "sources_count": len(sources),
        "verified_refs": [s["ref"] for s in sources if s["status"] == VERIFIED],
        "unverified_refs": [s["ref"] for s in sources if s["status"] == CITED_UNVERIFIED],
        "unknown_refs": sorted(n for n in passages if not 1 <= n <= len(items)),
    }
    return sources, summary
