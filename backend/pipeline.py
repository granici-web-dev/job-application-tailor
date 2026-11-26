from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from anthropic import Anthropic

from backend.analyze import analyze_job, names_a_position
from backend.errors import (
    ContactDetailsMissingError,
    FactCheckError,
    JobAnalysisError,
    JobTextMissingError,
    JobTitleMissingError,
    LetterPartsError,
)
from backend.factcheck import check_cv, check_letter, fact_check_correction
from backend.fetch import fetch_job_text, job_board_posting
from backend.grounding import skill_group_findings, with_master_skill_groups
from backend.headline import cv_headline, cv_language, position_name
from backend.humanize import humanize
from backend.models import JobAnalysis
from backend.profile import load_photo_bytes, load_profile
from backend.page_limit import fit_to_page_limit, kept_skill_groups
from backend.render_pdf import (
    CvLayout,
    cv_css,
    render_markdown_to_pdf,
    render_markdown_with_page_count,
    section_page_spans,
)
from backend.tailor_cv import (
    apply_position_headline,
    education_findings,
    entry_intro_findings,
    move_skills_after_experience,
    put_back_master_education,
    put_back_master_summary,
    split_off_education,
    split_off_summary,
    summary_variant,
    project_letter_sentence,
    tailor_cv,
    with_master_bullets,
    with_master_entry_intros,
    with_relevant_projects,
    with_summary_variant,
)
from backend.tailor_letter import (
    build_letterhead,
    changed_sentence_findings,
    intro_findings,
    parse_letter_template,
    restore_template_paragraph,
    tailor_letter,
    template_findings,
    unsolicited_intro_findings,
    with_project_sentence,
)
from backend.tracker import append_application
from backend.utils import (
    cover_letter_draft_filename,
    cover_letter_filename,
    cv_filename,
    resolve_unique_company_dir,
)

logger = logging.getLogger(__name__)

TRACKER_FILENAME = "applications_tracker.xlsx"
DRAFTS_DIRNAME = "_drafts"
# Next to a letter written unchecked: what the fact check held against it.
FACT_CHECK_FILENAME = "factcheck.txt"
# In the drafts, when the letter could not be read from the model's answers: those answers.
LETTER_RAW_FILENAME = "letter_raw_response.txt"
LETTER_MISSING_MESSAGE = "Письмо не сгенерировано: модель вернула его в неожиданном виде. CV готов."
MAX_FACT_CHECK_RETRIES = 2
# The letter gets one retry: a second rarely fixes what the first did not, and a letter that
# still fails goes back with its draft, to be corrected by hand. The draft is written to the
# folder all the same, marked as one, so a finding that turns out false costs no further run.
LETTER_FACT_CHECK_RETRIES = 1


@dataclass(frozen=True)
class PipelineResult:
    """Without a letter, `letter_error` says why, and there is no tracker row: the CV is ready,
    the application is not."""

    analysis: JobAnalysis
    company_dir: Path
    cv_pdf_path: Path
    cover_letter_pdf_path: Path | None
    tracker_path: Path
    tracker_row: int | None
    letter_error: str | None = None


def run_pipeline(
    *,
    job_url: str,
    job_text: str | None,
    output_dir: Path,
    profile_dir: Path,
    client: Anthropic,
    model: str,
    language: str | None,
    today: date,
    include_photo: bool = True,
    job_title: str | None = None,
    contact_person: str | None = None,
    address: str | None = None,
    ask_for_contact: bool = False,
) -> PipelineResult:
    # Text pasted by hand is the posting, whatever the link: it is never fetched.
    fetched_from_board = job_text is None and job_board_posting(job_url) is not None
    if job_text is None:
        logger.info("Fetching job posting from %s", job_url)
        job_text = fetch_job_text(job_url)

    logger.info("Analyzing job posting")
    try:
        analysis = analyze_job(job_text, client=client, model=model)
    except JobAnalysisError:
        if fetched_from_board:
            raise JobTextMissingError()
        raise
    if fetched_from_board and not analysis.job_title and not (analysis.hard_skills or analysis.key_responsibilities):
        # The platform's page without the posting, which its JavaScript would have loaded.
        logger.warning("The job platform's page at %s holds no posting; asking for its text", job_url)
        raise JobTextMissingError()
    # A position entered by hand for a posting that names none: an unsolicited application.
    unsolicited = bool(job_title and job_title.strip()) and not names_a_position(analysis.job_title)
    if job_title and job_title.strip():
        analysis = replace(analysis, job_title=job_title.strip())
    elif not names_a_position(analysis.job_title):
        # Never a page title or a guess in its place: the position goes on the CV and the letter.
        logger.warning("The posting names no position (%r); asking for one", analysis.job_title)
        raise JobTitleMissingError()
    # The recipient entered by hand stands over the analysis'; left empty, the analysis' stays.
    analysis = replace(
        analysis,
        contact_person=(contact_person or "").strip() or analysis.contact_person,
        address=(address or "").strip() or analysis.address,
    )
    if ask_for_contact and not (analysis.contact_person and analysis.address):
        logger.info("The posting names no contact person or no address; asking for them")
        raise ContactDetailsMissingError(contact_person=analysis.contact_person, address=analysis.address)

    logger.info("Loading profile from %s", profile_dir)
    profile = load_profile(profile_dir)
    logger.info("Using the '%s' summary for discipline '%s'", summary_variant(analysis.discipline), analysis.discipline)
    master_cv_markdown = with_summary_variant(profile.master_cv_markdown, analysis.discipline)
    # The letter's master keeps every project, so the fact check knows each one; its project
    # paragraph tells the one the CV leads its Projekte with.
    profile = replace(
        profile,
        master_cv_markdown=with_relevant_projects(master_cv_markdown, None),
        cover_letter_template=with_project_sentence(
            profile.cover_letter_template, project_letter_sentence(master_cv_markdown, analysis.discipline)
        ),
    )
    cv_profile = replace(
        profile, master_cv_markdown=with_relevant_projects(master_cv_markdown, analysis.discipline)
    )

    logger.info("Tailoring CV and cover letter for %s", analysis.company_name)
    posting_terms = analysis.hard_skills + analysis.keywords
    # Data the documents may quote that is not in the master CV, so its numbers are not findings.
    allowed_text = "\n".join(
        [profile.personal.as_contact_lines(), analysis.job_title or "", analysis.company_name or ""]
    )
    # A posting term inside these is the posting quoted, not a skill claimed.
    # Its form without the gender marker: the headline quotes it so.
    posting_names = [analysis.job_title or "", position_name(analysis.job_title), analysis.company_name or ""]
    photo = load_photo_bytes(profile.personal.photo_path)

    group_misses = 0

    def draft_cv(feedback: str | None) -> str:
        nonlocal group_misses
        cv = tailor_cv(analysis, cv_profile, client=client, model=model, language=language, feedback=feedback)
        # The summary is the master CV's paragraph, untouched by humanize; the fact check
        # still reads it, since it runs on the whole CV.
        cv, summary = split_off_summary(cv)
        # The education likewise: the master CV's section, word for word, never humanized.
        cv, education, after_education = split_off_education(cv)
        cv = humanize(cv, kind="cv", client=client, model=model)
        cv = put_back_master_summary(cv, summary, cv_profile.master_cv_markdown)
        cv = put_back_master_education(cv, education, after_education, cv_profile.master_cv_markdown)
        # Same for each entry's introduction: the master's own paragraph, whatever humanize did.
        cv = with_master_entry_intros(cv, cv_profile.master_cv_markdown)
        # And each entry's bullets: the master's set, in the model's order where it kept them.
        cv = with_master_bullets(cv, cv_profile.master_cv_markdown)
        # Written in code from the analysis, after humanize, so nothing rewords it.
        cv = apply_position_headline(cv, cv_headline(analysis.job_title, analysis.discipline, cv_language(cv)))
        if skill_group_findings(cv, cv_profile.master_cv_markdown):
            group_misses += 1
            # One retry for the groups; after that the master CV's groups stand in for them
            # rather than failing a CV whose only fault is their grouping.
            if group_misses > 1:
                logger.warning("The CV's skill groups left the master CV's twice; using the master's groups")
                cv = with_master_skill_groups(cv, cv_profile.master_cv_markdown)
        return cv

    def check_cv_facts(cv: str) -> list[str]:
        groups = [] if group_misses > 1 else skill_group_findings(cv, cv_profile.master_cv_markdown)
        intros = entry_intro_findings(cv, cv_profile.master_cv_markdown) + education_findings(
            cv, cv_profile.master_cv_markdown
        )
        return groups + intros + check_cv(
            cv,
            cv_profile.master_cv_markdown,
            posting_terms=posting_terms,
            allowed_text=allowed_text,
            posting_names=posting_names,
        )

    def finish_cv(cv: str) -> str:
        # After humanize, which rejects a candidate whose headings moved — including ours.
        return move_skills_after_experience(cv)

    def render_cv(cv: str, layout: CvLayout) -> tuple[bytes, int]:
        return render_markdown_with_page_count(
            cv, css=cv_css(layout), photo=photo, include_photo=include_photo, line_breaks=True
        )

    def locate_sections(cv: str, layout: CvLayout) -> list[tuple[int, int]]:
        return section_page_spans(
            cv, css=cv_css(layout), photo=photo, include_photo=include_photo, line_breaks=True
        )

    fitted = fit_to_page_limit(
        finish_cv(_fact_checked(draft_cv, check_cv_facts, kind="CV")),
        render_cv,
        posting_terms,
        locate_sections,
        kept_groups=kept_skill_groups(analysis.discipline),
    )
    cv_markdown, cv_pdf = fitted.markdown, fitted.pdf

    # No humanize pass on the letter: all but the opening and one sentence are the candidate's
    # own template, which a rewrite could only move away from.
    letter_template = parse_letter_template(profile.cover_letter_template)

    sentence_misses = 0

    def draft_letter(feedback: str | None) -> str:
        nonlocal sentence_misses
        letter = tailor_letter(
            analysis,
            profile,
            client=client,
            model=model,
            feedback=feedback,
            company_page=job_text if unsolicited else None,
        )
        if changed_sentence_findings(letter, letter_template, analysis, profile.master_cv_markdown):
            sentence_misses += 1
            # One retry for the changed sentence; after that the template's own paragraph
            # stands in for it rather than failing a letter whose only fault is style.
            if sentence_misses > 1:
                logger.warning("The changed CorLab sentence missed its limits twice; using the template paragraph")
                letter = restore_template_paragraph(letter, letter_template, analysis)
        return letter

    def check_letter_body(letter: str) -> list[str]:
        opening = unsolicited_intro_findings(letter, analysis) if unsolicited else []
        return template_findings(letter, letter_template, analysis) + changed_sentence_findings(
            letter, letter_template, analysis, profile.master_cv_markdown
        ) + intro_findings(letter) + opening + check_letter(
            letter,
            profile.master_cv_markdown,
            posting_terms=posting_terms,
            allowed_text=allowed_text,
            posting_names=posting_names,
        )

    def finish_letter(body: str) -> tuple[str, bytes]:
        # The letterhead is built from data and goes on after the check, which reads the body only.
        markdown = build_letterhead(profile.personal, analysis, today=today, letter_body=body) + body
        logger.info("Rendering the cover letter")
        return markdown, render_markdown_to_pdf(markdown, line_breaks=True)

    def write_documents(
        letter_markdown: str | None,
        letter_pdf: bytes | None,
        findings: list[str] | None = None,
        raw_answers: list[str] | None = None,
    ) -> _Written:
        return _write_documents(
            output_dir,
            full_name=profile.personal.full_name,
            company_name=analysis.company_name,
            cv_markdown=cv_markdown,
            cv_pdf=cv_pdf,
            letter_markdown=letter_markdown,
            letter_pdf=letter_pdf,
            findings=findings,
            raw_answers=raw_answers,
        )

    try:
        letter_body = _fact_checked(
            draft_letter,
            check_letter_body,
            kind="cover letter",
            retries=LETTER_FACT_CHECK_RETRIES,
            report_draft=True,
        )
    except FactCheckError as error:
        # The documents go out anyway, the letter marked as a draft and the findings beside
        # it: when a finding is false, the letter is ready as it stands. No tracker row — the
        # application is not ready to send until someone has read the findings.
        written = write_documents(*finish_letter(error.draft or ""), findings=error.findings)
        logger.warning("Wrote the unchecked cover letter as %s", written.cover_letter_pdf_path.name)
        raise
    except LetterPartsError as error:
        # The CV is paid for and ready; losing it to the letter would cost a whole new run.
        written = write_documents(None, None, raw_answers=error.raw_answers)
        logger.warning(
            "No cover letter: the model's answers are in %s", written.company_dir / DRAFTS_DIRNAME / LETTER_RAW_FILENAME
        )
        return PipelineResult(
            analysis=analysis,
            company_dir=written.company_dir,
            cv_pdf_path=written.cv_pdf_path,
            cover_letter_pdf_path=None,
            tracker_path=output_dir / TRACKER_FILENAME,
            tracker_row=None,
            letter_error=LETTER_MISSING_MESSAGE,
        )
    logger.info("Cover letter body has %d words", len(letter_body.split()))
    written = write_documents(*finish_letter(letter_body))

    tracker_path = output_dir / TRACKER_FILENAME
    tracker_row = append_application(
        tracker_path,
        analysis,
        job_url=job_url,
        created_on=today,
        cv_file=f"{written.company_dir.name}/{written.cv_pdf_path.name}",
        cover_letter_file=f"{written.company_dir.name}/{written.cover_letter_pdf_path.name}",
        location=analysis.location,
    )
    logger.info("Appended tracker row %d", tracker_row)

    return PipelineResult(
        analysis=analysis,
        company_dir=written.company_dir,
        cv_pdf_path=written.cv_pdf_path,
        cover_letter_pdf_path=written.cover_letter_pdf_path,
        tracker_path=tracker_path,
        tracker_row=tracker_row,
    )


@dataclass(frozen=True)
class _Written:
    company_dir: Path
    cv_pdf_path: Path
    cover_letter_pdf_path: Path | None


def _write_documents(
    output_dir: Path,
    *,
    full_name: str,
    company_name: str,
    cv_markdown: str,
    cv_pdf: bytes,
    letter_markdown: str | None,
    letter_pdf: bytes | None,
    findings: list[str] | None = None,
    raw_answers: list[str] | None = None,
) -> _Written:
    """The PDFs and their markdown drafts in a fresh company folder.

    With `findings`, the letter is one the fact check rejected: its file is marked as a draft
    and the findings are written beside it, so it can be judged without another run. Without
    a letter, the CV goes alone and `raw_answers`, the model's unreadable ones, go to the drafts.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    company_dir = resolve_unique_company_dir(output_dir, company_name)
    drafts_dir = company_dir / DRAFTS_DIRNAME
    drafts_dir.mkdir(parents=True)

    cv_pdf_path = company_dir / cv_filename(full_name, company_name)
    cv_pdf_path.write_bytes(cv_pdf)
    (drafts_dir / "cv.md").write_text(cv_markdown, encoding="utf-8")
    if letter_markdown is None or letter_pdf is None:
        (drafts_dir / LETTER_RAW_FILENAME).write_text(
            "\n\n".join(f"--- Attempt {n} ---\n{answer}" for n, answer in enumerate(raw_answers or [], 1)),
            encoding="utf-8",
        )
        logger.info("Wrote %s without a cover letter", cv_pdf_path.name)
        return _Written(company_dir, cv_pdf_path, None)

    letter_name = (cover_letter_draft_filename if findings else cover_letter_filename)(full_name, company_name)
    cover_letter_pdf_path = company_dir / letter_name
    cover_letter_pdf_path.write_bytes(letter_pdf)
    (drafts_dir / "cover_letter.md").write_text(letter_markdown, encoding="utf-8")
    if findings:
        (company_dir / FACT_CHECK_FILENAME).write_text(
            "The cover letter failed the fact check:\n" + "".join(f"- {finding}\n" for finding in findings),
            encoding="utf-8",
        )
    logger.info("Wrote %s and %s", cv_pdf_path.name, cover_letter_pdf_path.name)
    return _Written(company_dir, cv_pdf_path, cover_letter_pdf_path)


def _fact_checked(
    draft: Callable[[str | None], str],
    check: Callable[[str], list[str]],
    *,
    kind: str,
    retries: int = MAX_FACT_CHECK_RETRIES,
    report_draft: bool = False,
) -> str:
    """A draft that passes the fact check, or FactCheckError — never a draft that fails it.

    Each failed attempt is retried with its findings attached, up to `retries` times. The
    error carries the findings and the last draft; with `report_draft`, its message quotes
    the draft too, so it can be corrected by hand.
    """
    feedback: str | None = None
    findings: list[str] = []
    text = ""
    attempts = retries + 1
    for attempt in range(1, attempts + 1):
        text = draft(feedback)
        findings = check(text)
        if not findings:
            if attempt > 1:
                logger.info("The %s passed the fact check on attempt %d", kind, attempt)
            return text
        logger.warning(
            "The %s failed the fact check on attempt %d of %d:\n- %s",
            kind, attempt, attempts, "\n- ".join(findings),
        )
        feedback = fact_check_correction(findings)
    message = (
        f"The {kind} still states things the master CV does not back after {attempts} attempts, "
        "so no documents were written:\n- " + "\n- ".join(findings)
    )
    if report_draft:
        message += f"\n\nThe last draft, to correct by hand:\n\n{text.strip()}"
    raise FactCheckError(message, draft=text, findings=findings)


