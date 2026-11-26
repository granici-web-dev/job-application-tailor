import json
import logging
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.errors import LetterPartsError, LLMError, ProfileError
from backend.models import JobAnalysis
from backend.profile import PersonalInfo, Profile
from backend.tailor_letter import (
    assemble_letter,
    build_letterhead,
    build_letter_prompt,
    changed_sentence_findings,
    intro_findings,
    parse_letter_template,
    restore_template_paragraph,
    stack_match,
    tailor_letter,
    template_findings,
    unsolicited_intro_findings,
)

ANSWERS_DIR = Path(__file__).parent / "fixtures" / "letter_answers"

GERMAN_BODY = "Sehr geehrte Damen und Herren,\n\nText.\n\nMit freundlichen Grüßen\nSerghei Granici"
ENGLISH_BODY = "Dear Sir or Madam,\n\nText.\n\nKind regards,\nSerghei Granici"

PERSONAL = PersonalInfo(
    full_name="Serghei Granici",
    email="granici.design@gmail.com",
    phone="+49 1727014108",
    location="Wacholderweg 6, 53757 Sankt Augustin",
    linkedin=None,
    github=None,
    languages=[],
    photo_path=None,
)


def _analysis(**overrides):
    defaults = dict(
        company_name="Musterfirma Testwerk GmbH",
        job_title="Frontend Developer (m/w/d)",
        employment_type="onsite",
        employee_count=None,
        location="Köln",
        contact_person=None,
        hard_skills=[],
        soft_skills=[],
        keywords=[],
        key_responsibilities=[],
        language_requirements=[],
    )
    return JobAnalysis(**{**defaults, **overrides})


def test_german_letterhead_carries_sender_recipient_date_and_betreff():
    head = build_letterhead(PERSONAL, _analysis(), today=date(2026, 7, 27), letter_body=GERMAN_BODY)

    assert head.startswith(
        '<p class="letter-sender">Serghei Granici<br>Wacholderweg 6, 53757 Sankt Augustin'
        "<br>+49 1727014108 · granici.design@gmail.com</p>"
    )
    assert '<p class="letter-recipient">Musterfirma Testwerk GmbH<br>Köln</p>' in head
    assert '<p class="letter-date">Sankt Augustin, 27. Juli 2026</p>' in head
    assert '<p class="letter-subject">Bewerbung als Frontend Developer (m/w/d)</p>' in head
    assert head.endswith("\n\n")


def test_a_postal_address_takes_the_place_of_the_city():
    head = build_letterhead(
        PERSONAL,
        _analysis(contact_person="Frau Anna Müller", address="Hohenstaufenring 62, 50674 Köln"),
        today=date(2026, 7, 27),
        letter_body=GERMAN_BODY,
    )

    assert (
        '<p class="letter-recipient">Musterfirma Testwerk GmbH<br>z. Hd. Frau Anna Müller'
        "<br>Hohenstaufenring 62<br>50674 Köln</p>"
    ) in head


def test_english_letter_gets_an_english_subject_and_date():
    head = build_letterhead(PERSONAL, _analysis(), today=date(2026, 7, 27), letter_body=ENGLISH_BODY)

    assert '<p class="letter-subject">Application for Frontend Developer (m/w/d)</p>' in head
    assert "27 July 2026" in head
    assert "Bewerbung" not in head


def test_recipient_carries_a_named_contact_person():
    head = build_letterhead(
        PERSONAL,
        _analysis(contact_person="Frau Sennhenn"),
        today=date(2026, 7, 27),
        letter_body=GERMAN_BODY,
    )

    assert (
        '<p class="letter-recipient">Musterfirma Testwerk GmbH<br>z. Hd. Frau Sennhenn<br>Köln</p>'
        in head
    )


def test_english_recipient_uses_attn():
    head = build_letterhead(
        PERSONAL,
        _analysis(contact_person="Ms Sennhenn"),
        today=date(2026, 7, 27),
        letter_body=ENGLISH_BODY,
    )

    assert "Attn: Ms Sennhenn" in head
    assert "z. Hd." not in head


def test_recipient_omits_an_unknown_location():
    head = build_letterhead(
        PERSONAL, _analysis(location=None), today=date(2026, 7, 27), letter_body=GERMAN_BODY
    )

    assert '<p class="letter-recipient">Musterfirma Testwerk GmbH</p>' in head


def test_ampersand_in_the_job_title_is_escaped():
    head = build_letterhead(
        PERSONAL,
        _analysis(job_title="Frontend Developer – React & TypeScript"),
        today=date(2026, 7, 27),
        letter_body=GERMAN_BODY,
    )

    assert "React &amp; TypeScript" in head
    assert "React & TypeScript" not in head


def test_date_line_falls_back_to_the_bare_date_without_a_sender_location():
    anonymous = PersonalInfo(
        full_name="Serghei Granici",
        email="granici.design@gmail.com",
        phone=None,
        location=None,
        linkedin=None,
        github=None,
        languages=[],
        photo_path=None,
    )

    head = build_letterhead(anonymous, _analysis(), today=date(2026, 7, 27), letter_body=GERMAN_BODY)

    assert '<p class="letter-date">27. Juli 2026</p>' in head
    assert head.startswith('<p class="letter-sender">Serghei Granici<br>granici.design@gmail.com</p>')


TEMPLATE = """<!-- Kommentar. -->

[ANREDE — z. B. „Sehr geehrte Frau Sennhenn,"]

mit großem Interesse habe ich Ihre Ausschreibung als [POSITION] gelesen.

Aktuell verantworte ich bei CorLab Projekte komplett selbst. Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister. Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.

Davor war ich über zehn Jahre im UI/UX-Design tätig.

Ich bringe mich gerne langfristig bei [UNTERNEHMEN] ein.

Mit freundlichen Grüßen
Serghei Granici"""

CORLAB = (
    "Aktuell verantworte ich bei CorLab Projekte komplett selbst. Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister. Das staatliche Arzneimittelüberwachungssystem habe ich auditiert."
)


def _letter(adjusted=CORLAB, intro="Ihre Ausschreibung hat mich angesprochen."):
    return assemble_letter(
        parse_letter_template(TEMPLATE),
        _analysis(),
        salutation="Sehr geehrte Damen und Herren,",
        intro=intro,
        adjusted=adjusted,
    )


def _findings(letter):
    return template_findings(letter, parse_letter_template(TEMPLATE), _analysis())


def test_the_template_splits_into_the_parts_the_letter_is_built_from():
    template = parse_letter_template(TEMPLATE)

    assert template.intro.startswith("mit großem Interesse")
    assert template.adjustable == CORLAB
    assert template.fixed == (
        "Davor war ich über zehn Jahre im UI/UX-Design tätig.",
        "Ich bringe mich gerne langfristig bei [UNTERNEHMEN] ein.",
    )
    assert template.signature == "Mit freundlichen Grüßen\nSerghei Granici"


def test_a_template_without_enough_paragraphs_is_rejected():
    with pytest.raises(ProfileError):
        parse_letter_template("[ANREDE]\n\nText.\n\nGrüße")


def test_the_fixed_paragraphs_go_in_word_for_word_with_placeholders_filled():
    letter = _letter()

    assert letter.startswith("Sehr geehrte Damen und Herren,\n\nIhre Ausschreibung hat mich angesprochen.")
    assert "Ich bringe mich gerne langfristig bei Musterfirma Testwerk GmbH ein." in letter
    assert letter.endswith("Mit freundlichen Grüßen\nSerghei Granici")
    assert _findings(letter) == []


def test_one_added_sentence_in_the_adjustable_paragraph_is_allowed():
    added = CORLAB + " Dabei arbeite ich durchgängig mit Claude Code."
    added_in_between = CORLAB.replace(
        "Sportregister. Das", "Sportregister. Dabei arbeite ich durchgängig mit Claude Code. Das"
    )

    assert _findings(_letter(adjusted=added)) == []
    assert _findings(_letter(adjusted=added_in_between)) == []


def test_a_replaced_template_sentence_is_caught():
    replaced = CORLAB.replace(
        "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.", "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert und neu gestaltet."
    )

    assert _findings(_letter(adjusted=replaced)) == [
        "In the paragraph starting 'Aktuell verantworte ich bei CorLab Projekte …', the template's sentence "
        "'Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.' is missing or changed. Every sentence of the template "
        "stays word for word; you may only add one of your own."
    ]


def test_a_dropped_template_sentence_is_caught():
    dropped = CORLAB.replace(" Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister.", "")

    findings = _findings(_letter(adjusted=dropped))

    assert len(findings) == 1
    assert "'Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister.' is missing or changed" in findings[0]


def test_reordered_template_sentences_are_caught():
    reordered = (
        "Aktuell verantworte ich bei CorLab Projekte komplett selbst. Das staatliche Arzneimittelüberwachungssystem habe ich auditiert. Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister."
    )

    assert _findings(_letter(adjusted=reordered)) == [
        "In the paragraph starting 'Aktuell verantworte ich bei CorLab Projekte …', the template's "
        "sentences must stay in the template's order."
    ]


def test_two_added_sentences_are_caught():
    adjusted = CORLAB + " Dabei arbeite ich mit Claude Code. Außerdem prüfe ich die Barrierefreiheit."

    assert _findings(_letter(adjusted=adjusted)) == [
        "In the paragraph starting 'Aktuell verantworte ich bei CorLab Projekte …', you added 2 "
        "sentences; add at most 1."
    ]


def test_a_reworded_fixed_paragraph_is_caught():
    letter = _letter().replace("über zehn Jahre", "mehr als zehn Jahre")

    assert _findings(letter) == [
        "The paragraph starting 'Davor war ich über zehn Jahre …' must match the template word for word."
    ]


def test_an_opening_split_into_two_paragraphs_is_caught():
    findings = _findings(_letter(intro="Erster Absatz.\n\nZweiter Absatz."))

    assert len(findings) == 1
    assert "The letter has 7 paragraphs; it must have 6" in findings[0]


def test_a_leftover_placeholder_is_caught():
    findings = _findings(_letter(intro="Ihre Ausschreibung als [POSITION] hat mich angesprochen."))

    assert findings == ["The letter still contains template placeholders: [POSITION]."]


def test_a_letter_over_300_words_is_caught():
    findings = _findings(_letter(intro="Wort " * 300))

    assert len(findings) == 1
    assert "the limit is 300" in findings[0]


def _profile(template=TEMPLATE):
    return Profile(
        master_cv_markdown="# Serghei Granici",
        cover_letter_template=template,
        personal=PERSONAL,
    )


def _client(text):
    client = Mock()
    client.messages.create.return_value = SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])
    return client


def test_tailor_letter_assembles_the_model_parts_around_the_template():
    parts = {
        "salutation": "Sehr geehrte Damen und Herren,",
        "intro": "Ihre Ausschreibung hat mich angesprochen.",
        "adjusted_paragraph": CORLAB,
    }
    client = _client("```json\n" + json.dumps(parts) + "\n```")

    letter = tailor_letter(_analysis(), _profile(), client=client, model="m", feedback="## Fact check\n- x")

    assert letter == _letter()
    request = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "## Paragraph you may adjust by one sentence\n" + CORLAB in request
    assert request.endswith("## Fact check\n- x")


def test_tailor_letter_rejects_an_answer_that_is_not_the_three_parts_twice():
    client = _client("Sehr geehrte Damen und Herren, ...")

    with pytest.raises(LLMError, match="after 2 attempts"):
        tailor_letter(_analysis(), _profile(), client=client, model="m")

    assert client.messages.create.call_count == 2


def test_tailor_letter_asks_once_more_after_an_answer_that_is_not_json():
    parts = {"salutation": "Sehr geehrte Damen und Herren,", "intro": "Ihre Ausschreibung hat mich angesprochen.", "adjusted_paragraph": CORLAB}
    client = Mock()
    client.messages.create.side_effect = [
        SimpleNamespace(content=[SimpleNamespace(type="text", text=_answer("truncated.txt"))]),
        SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(parts))]),
    ]

    assert tailor_letter(_analysis(), _profile(), client=client, model="m") == _letter()
    first, second = (call.kwargs["messages"][0]["content"] for call in client.messages.create.call_args_list)
    assert first == second


def _answer(name):
    return (ANSWERS_DIR / name).read_text(encoding="utf-8")


def _tool_call(tool_input, text=""):
    content = [SimpleNamespace(type="tool_use", name="letter_parts", input=tool_input)]
    if text:
        content.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(content=content, stop_reason="tool_use")


def test_tailor_letter_asks_for_the_parts_through_the_letter_tool():
    parts = {"salutation": "Sehr geehrte Damen und Herren,", "intro": "Ihre Ausschreibung hat mich angesprochen.", "adjusted_paragraph": CORLAB}
    client = Mock()
    client.messages.create.return_value = _tool_call(parts)

    assert tailor_letter(_analysis(), _profile(), client=client, model="m") == _letter()
    request = client.messages.create.call_args.kwargs
    assert request["tool_choice"] == {"type": "tool", "name": "letter_parts"}
    (tool,) = request["tools"]
    assert tool["strict"] is True
    assert tool["input_schema"]["required"] == ["salutation", "intro", "adjusted_paragraph"]


@pytest.mark.parametrize("name", ["fenced.txt", "prose_around.txt"])
def test_a_text_answer_is_read_past_its_fences_and_the_words_around_it(name):
    client = _client(_answer(name))

    assert tailor_letter(_analysis(), _profile(), client=client, model="m") == _letter()
    assert client.messages.create.call_count == 1


@pytest.mark.parametrize("name", ["truncated.txt", "empty.txt"])
def test_an_answer_with_no_whole_parts_fails_after_two_attempts_and_keeps_the_answers(name, caplog):
    client = _client(_answer(name))

    with caplog.at_level(logging.WARNING), pytest.raises(LetterPartsError, match="after 2 attempts") as caught:
        tailor_letter(_analysis(), _profile(), client=client, model="m")

    assert client.messages.create.call_count == 2
    assert len(caught.value.raw_answers) == 2
    assert all(_answer(name) in raw for raw in caught.value.raw_answers)
    # The answers quote the candidate's CV: they go to a file, never to the log.
    assert "CorLab" not in caplog.text
    assert "attempt 2 of 2" in caplog.text


def test_a_tool_call_missing_a_part_is_asked_for_again():
    parts = {"salutation": "Sehr geehrte Damen und Herren,", "intro": "Ihre Ausschreibung hat mich angesprochen.", "adjusted_paragraph": CORLAB}
    client = Mock()
    client.messages.create.side_effect = [_tool_call({**parts, "intro": ""}), _tool_call(parts)]

    assert tailor_letter(_analysis(), _profile(), client=client, model="m") == _letter()
    assert client.messages.create.call_count == 2


def test_a_template_without_the_company_placeholder_needs_none():
    template_text = TEMPLATE.replace("bei [UNTERNEHMEN]", "in Ihr Team")
    template = parse_letter_template(template_text)
    letter = assemble_letter(
        template, _analysis(), salutation="Sehr geehrte Damen und Herren,", intro="Einleitung.", adjusted=CORLAB
    )

    assert "Ich bringe mich gerne langfristig in Ihr Team ein." in letter
    assert template_findings(letter, template, _analysis()) == []



def _sentence_findings(adjusted):
    return changed_sentence_findings(_letter(adjusted=adjusted), parse_letter_template(TEMPLATE), _analysis())


def test_a_short_changed_sentence_without_a_dash_passes():
    assert _sentence_findings(CORLAB + " Dabei arbeite ich durchgängig mit Claude Code.") == []


def test_the_template_paragraph_itself_passes_even_with_its_own_dashes():
    template = TEMPLATE.replace("Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.", "Das staatliche Arzneimittelüberwachungssystem – bestehend – habe ich auditiert.")
    corlab = CORLAB.replace("Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.", "Das staatliche Arzneimittelüberwachungssystem – bestehend – habe ich auditiert.")
    letter = assemble_letter(
        parse_letter_template(template), _analysis(), salutation="Hallo,", intro="Einleitung.", adjusted=corlab
    )

    assert changed_sentence_findings(letter, parse_letter_template(template), _analysis()) == []


def test_a_changed_sentence_over_30_words_is_caught():
    long_sentence = "Dabei " + "arbeite " * 30 + "ich."

    findings = _sentence_findings(CORLAB + " " + long_sentence)

    assert findings == [
        "The sentence you changed in the paragraph starting 'Aktuell verantworte ich bei CorLab Projekte …' "
        "has 32 words; the limit is 30."
    ]


def test_a_changed_sentence_with_a_dash_insertion_is_caught():
    findings = _sentence_findings(CORLAB + " Dabei arbeite ich – durchgängig – mit Claude Code.")

    assert len(findings) == 1
    assert "sets off an insertion with a dash" in findings[0]


def test_a_hyphen_inside_a_compound_is_not_a_dash():
    assert _sentence_findings(CORLAB + " Dabei führe ich den WCAG-2.2-AA-Audit durch.") == []


def test_the_template_paragraph_can_be_put_back():
    letter = _letter(adjusted=CORLAB + " Dabei arbeite ich – durchgängig – mit Claude Code.")

    restored = restore_template_paragraph(letter, parse_letter_template(TEMPLATE), _analysis())

    assert restored == _letter()


UNSOLICITED = _analysis(job_title="Fullstack-Entwickler", company_name="Lichtwerk Digital GmbH")


def _letter_opening(intro):
    return f"Sehr geehrte Frau Weber,\n\n{intro}\n\nAktuell verantworte ich Projekte.\n\nMit freundlichen Grüßen\nSerghei Granici"


def test_an_unsolicited_opening_that_speaks_of_the_company_passes():
    letter = _letter_opening(
        "ich bewerbe mich initiativ als Fullstack-Entwickler bei der Lichtwerk Digital GmbH. "
        "Die Agentur entwickelt Webanwendungen und Portale für den Mittelstand."
    )

    assert unsolicited_intro_findings(letter, UNSOLICITED) == []


def test_an_opening_that_describes_the_posting_has_no_forbidden_wording():
    letter = _letter_opening(
        "die Stelle als Fullstack-Entwickler bei der Lichtwerk Digital GmbH verbindet AdTech und SaaS "
        "– eine Kombination, die mich besonders anspricht."
    )

    assert intro_findings(letter) == []


def test_an_opening_with_the_prompts_forbidden_claim_is_caught():
    letter = _letter_opening(
        "die Stelle reizt mich sehr – an dieser Schnittstelle arbeite ich bereits."
    )

    findings = intro_findings(letter)

    assert len(findings) == 1
    assert findings[0].startswith("The opening paragraph says 'arbeite ich bereits'.")


def test_an_unsolicited_opening_that_reads_as_a_vacancy_is_caught():
    letter = _letter_opening(
        "die Stelle als Fullstack-Entwickler bei der Lichtwerk Digital GmbH reizt mich. "
        "Die Ausschreibung verbindet Frontend und Backend."
    )

    assert unsolicited_intro_findings(letter, UNSOLICITED) == [
        "The opening paragraph must begin with 'ich bewerbe mich initiativ als Fullstack-Entwickler bei "
        "Lichtwerk Digital GmbH'.",
        "The opening paragraph says 'Ausschreibung'. This is an unsolicited application: there is no "
        "vacancy, so Stelle, Ausschreibung and Position never appear in it.",
        "The opening paragraph says 'Stelle'. This is an unsolicited application: there is no "
        "vacancy, so Stelle, Ausschreibung and Position never appear in it.",
    ]


def test_an_opening_with_a_capital_ich_after_the_salutation_is_caught():
    letter = _letter_opening(
        "Ich bewerbe mich initiativ als Fullstack-Entwickler bei der Lichtwerk Digital GmbH. "
        "Die Agentur entwickelt Webanwendungen."
    )

    assert unsolicited_intro_findings(letter, UNSOLICITED) == [
        "The opening paragraph must begin with 'ich bewerbe mich initiativ als Fullstack-Entwickler bei "
        "Lichtwerk Digital GmbH'."
    ]


def test_a_vacancy_word_inside_a_compound_is_caught_too():
    letter = _letter_opening(
        "ich bewerbe mich initiativ als Fullstack-Entwickler bei der Lichtwerk Digital GmbH. "
        "Eine Stellenanzeige habe ich nicht gefunden, die Positionen sind besetzt."
    )

    assert [finding.split("'")[1] for finding in unsolicited_intro_findings(letter, UNSOLICITED)] == [
        "Positionen",
        "Stellenanzeige",
    ]


def test_the_unsolicited_prompt_carries_the_opening_and_the_company_page():
    profile = Profile(
        personal=PERSONAL,
        master_cv_markdown="# Serghei Granici\n\n## Kenntnisse\n\n- **Frontend:** React\n",
        cover_letter_template=TEMPLATE,
    )
    template = parse_letter_template(TEMPLATE)

    _, plain = build_letter_prompt(UNSOLICITED, profile, template)
    _, unsolicited = build_letter_prompt(UNSOLICITED, profile, template, "Wir sind eine Digitalagentur in Köln.")

    assert "## Unsolicited application" not in plain
    assert "'ich bewerbe mich initiativ als Fullstack-Entwickler bei Lichtwerk Digital GmbH'" in unsolicited
    assert "## The company's page\nWir sind eine Digitalagentur in Köln." in unsolicited


PLACEMENT_MASTER = """# Serghei Granici

## Kenntnisse

- **Qualität:** Cognitive Walkthrough, Accessibility (WCAG 2.2 AA)
- **AI & Tools:** Claude Code

## Berufserfahrung

### Product Designer — CorLab (Praktikum)

_05/2026 – heute_

**Nationales Sportregister für ein Ministerium der Republik Moldau – Design und Entwicklung:**

- Cognitive Walkthrough und WCAG-2.2-AA-Audit vor der Umsetzung

**Staatliches Arzneimittelüberwachungssystem der Republik Moldau – Audit, Redesign und Umsetzung:**

- UX/UI-Audit: 48 Befunde
"""
WCAG = "Dabei habe ich einen WCAG-2.2-AA-Audit durchgeführt."


def _placement(adjusted):
    return changed_sentence_findings(
        _letter(adjusted=adjusted), parse_letter_template(TEMPLATE), _analysis(), PLACEMENT_MASTER
    )


def test_an_added_sentence_after_its_own_system_passes():
    after_first_system = CORLAB.replace("Sportregister. Das", f"Sportregister. {WCAG} Das")

    assert _placement(after_first_system) == []


def test_an_added_sentence_after_another_system_is_caught():
    assert _placement(CORLAB + " " + WCAG) == [
        f"The sentence you added, '{WCAG}', is about the system 'Nationales Sportregister für ein Ministerium "
        "der Republik Moldau – Design und Entwicklung', so it goes directly after the template's sentence "
        "'Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister.'."
    ]


def test_a_sentence_about_no_one_system_goes_after_the_first_sentence():
    general = "Dabei arbeite ich durchgängig mit Claude Code."
    after_first = CORLAB.replace("selbst. Für", f"selbst. {general} Für")

    assert _placement(after_first) == []
    assert _placement(CORLAB + " " + general)[0].endswith(
        "is about the position as a whole, so it goes directly after the template's sentence "
        "'Aktuell verantworte ich bei CorLab Projekte komplett selbst.'."
    )


def test_without_an_added_sentence_there_is_nothing_to_place():
    assert _placement(CORLAB) == []


def test_a_skill_listed_under_no_system_does_not_move_the_sentence_off_its_system():
    """"Accessibility" is a skill only; the WCAG audit still places the sentence at the Sportregister."""
    sentence = "Dabei habe ich einen Cognitive Walkthrough und einen Accessibility (WCAG 2.2 AA)-Audit durchgeführt."
    after_first_system = CORLAB.replace("Sportregister. Das", f"Sportregister. {sentence} Das")

    assert _placement(after_first_system) == []
    assert "is about the system 'Nationales Sportregister" in _placement(CORLAB + " " + sentence)[0]


STACK_TEMPLATE = TEMPLATE.replace(
    "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.",
    "Für eine Arztpraxis habe ich eine Plattform gebaut. Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.",
)
STACK_CORLAB = CORLAB.replace(
    "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.",
    "Für eine Arztpraxis habe ich eine Plattform gebaut. Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.",
)
STACK_MASTER = PLACEMENT_MASTER + """
**Website und Back Office für eine Kinderarzt- und Ernährungspraxis (Moldau) – Fullstack-Plattform:**

- Online-Zahlung und Terminbuchung
- Tech-Stack: Next.js 16, React 19, TypeScript, NestJS 11, Prisma 7, PostgreSQL 16, Nx / pnpm, Docker, Vercel
"""
STACK_SENTENCE = "Der Stack ist derselbe, den Sie suchen – und Claude Code ist dabei mein tägliches Werkzeug."
STACK_POSTING = _analysis(hard_skills=["Node.js", "PostgreSQL", "TypeScript"], keywords=["Claude Code", "React"])


def _stack_letter(adjusted, analysis=STACK_POSTING):
    template = parse_letter_template(STACK_TEMPLATE)
    letter = assemble_letter(template, analysis, salutation="Hallo,", intro="Einleitung.", adjusted=adjusted)
    return changed_sentence_findings(letter, template, analysis, STACK_MASTER)


def test_a_posting_sharing_two_technologies_with_a_system_gets_a_stack_match():
    match = stack_match(STACK_POSTING, parse_letter_template(STACK_TEMPLATE), STACK_MASTER)

    assert match.unit.startswith("Website und Back Office für eine Kinderarzt")
    assert match.shared == ["React", "TypeScript", "PostgreSQL"]
    assert match.anchor == "Für eine Arztpraxis habe ich eine Plattform gebaut."


def test_one_shared_technology_is_no_stack_match():
    one = _analysis(hard_skills=["PostgreSQL", "Java"], keywords=[])

    assert stack_match(one, parse_letter_template(STACK_TEMPLATE), STACK_MASTER) is None


def test_the_stack_sentence_goes_after_the_arztpraxis_sentence():
    after_practice = STACK_CORLAB.replace("gebaut. Das", f"gebaut. {STACK_SENTENCE} Das")

    assert _stack_letter(after_practice) == []
    assert "goes directly after the template's sentence 'Für eine Arztpraxis habe ich eine Plattform gebaut.'" in (
        _stack_letter(STACK_CORLAB + " " + STACK_SENTENCE)[0]
    )


def test_without_a_stack_match_the_sentence_goes_after_the_first_sentence_as_before():
    no_match = _analysis(hard_skills=["Java"], keywords=[])
    after_practice = STACK_CORLAB.replace("gebaut. Das", f"gebaut. {STACK_SENTENCE} Das")

    assert "is about the position as a whole" in _stack_letter(after_practice, no_match)[0]


def test_the_prompt_names_the_shared_stack_only_when_there_is_one():
    profile = Profile(master_cv_markdown=STACK_MASTER, cover_letter_template=STACK_TEMPLATE, personal=PERSONAL)
    template = parse_letter_template(STACK_TEMPLATE)

    _, with_match = build_letter_prompt(STACK_POSTING, profile, template)
    _, without = build_letter_prompt(_analysis(hard_skills=["Java"]), profile, template)

    assert "## Stack match\nThe posting asks for 3 technologies" in with_match
    assert "React, TypeScript, PostgreSQL" in with_match
    assert "'Für eine Arztpraxis habe ich eine Plattform gebaut.'" in with_match
    assert "Der Stack ist derselbe, den Sie suchen" in with_match
    assert "## Stack match" not in without


def test_a_single_dash_joining_two_clauses_is_not_an_insertion():
    assert _sentence_findings(CORLAB + " " + STACK_SENTENCE) == []
