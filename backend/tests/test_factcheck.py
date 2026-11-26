from backend.factcheck import check_cv, check_letter, fact_check_correction, sentence_unit

MASTER = """# Serghei Granici

## Persönliche Daten

- **Telefon:** +49 1727014108

## Profil

Frontend Developer mit abgeschlossener Weiterbildung zum Fullstack Developer, über 10 Jahren Erfahrung im UI/UX-Design und Fokus auf AI-gestützte Entwicklung.

## Kenntnisse und Fähigkeiten

- **Frontend:** HTML, TypeScript, React, Next.js
- **Backend & Daten:** NestJS, REST API, PostgreSQL, Prisma
- **UI/UX Design:** Designsysteme, Komponentenbibliotheken, Prototyping
- **Qualität:** UX/UI-Audits, Cognitive Walkthrough, Accessibility (WCAG 2.2 AA)
- **AI & Tools:** Claude Code, Figma

## Berufserfahrung

### AI-native Product Designer & Full-stack Developer — CorLab (Praktikum)

_05/2026 – heute_

Eigenverantwortliche Leitung von Projekten, durchgängig mit Claude Code.

**Nationales Sportregister für ein Ministerium der Republik Moldau – Design und Entwicklung:**

- Prototypen für 6 Rollen auf dem staatlichen Design-System
- Cognitive Walkthrough und WCAG-2.2-AA-Audit vor der Übergabe in die Entwicklung

**Staatliches Arzneimittelüberwachungssystem der Republik Moldau – Audit, Redesign und Umsetzung:**

- UX/UI-Audit über 6 Rollen und 3 Sprachen: 48 Befunde
- Redesign auf Basis des Audits

### Senior UI/UX Designer — dilotec GmbH, Köln

_03/2020 – 07/2025_

- Aufbau und Pflege von Designsystemen und Komponentenbibliotheken in Figma

### Webdesigner — StarSoft SRL, Chisinau

_06/2014 – 04/2016_

- UI/UX für Web-Anwendungen

## Projekte

### Website und Back Office für eine Kinderarzt- und Ernährungspraxis (Moldau)

_2026 – heute_

- Öffentliche Website in drei Sprachen mit eigenem CMS

**Tech-Stack:** Next.js 16, React 19, TypeScript, NestJS 11, Prisma 7, PostgreSQL 16

## Ausbildung

### Weiterbildung zum Fullstack Developer — IT Career Hub, Berlin

_09/2025 – 07/2026 (abgeschlossen)_

- Tech-Stack: HTML, TypeScript, React, REST API

## Sprachen

- Deutsch — fließend (B2–C1)
"""

LETTER = """Sehr geehrte Damen und Herren,

mit großem Interesse habe ich Ihre Ausschreibung gelesen.

Aktuell arbeite ich als AI-native Product Designer & Full-stack Developer bei CorLab. Für ein Ministerium der Republik Moldau entwerfe ich Prototypen für sechs Rollen. Das staatliche Arzneimittelüberwachungssystem habe ich auditiert und neu gestaltet.

Davor war ich über zehn Jahre im UI/UX-Design tätig, zuletzt bei der dilotec GmbH.

Im Juli 2026 habe ich meine Weiterbildung abgeschlossen. Daneben habe ich eine Plattform für eine Arztpraxis gebaut – mit Next.js, NestJS, Prisma und PostgreSQL.

Mit freundlichen Grüßen
Serghei Granici
"""


def _cv(master=MASTER, **replacements):
    for old, new in replacements.items():
        assert old in master, old
        master = master.replace(old, new)
    return master


def _check_cv(cv, posting_terms=()):
    return check_cv(cv, MASTER, posting_terms=list(posting_terms))


def _check_letter(letter, posting_terms=()):
    return check_letter(letter, MASTER, posting_terms=list(posting_terms))


def test_the_master_cv_passes_its_own_check():
    assert _check_cv(MASTER) == []


def test_a_letter_that_keeps_every_fact_in_place_passes():
    assert _check_letter(LETTER) == []


def test_ten_years_extended_to_wcag_audits_in_the_profile_is_caught():
    cv = _cv(
        **{
            "über 10 Jahren Erfahrung im UI/UX-Design und Fokus auf AI-gestützte Entwicklung.": (
                "Über 10 Jahre UI/UX-Erfahrung in Designsystemen, Komponentenbibliotheken und "
                "WCAG-Audits."
            )
        }
    )

    findings = _check_cv(cv)

    assert any("'WCAG" in finding and "10 years" in finding for finding in findings)
    assert any("'Designsysteme'" in finding and "10 years" in finding for finding in findings)


def test_a_list_after_a_colon_still_counts_as_part_of_the_years_claim():
    cv = _cv(
        **{
            "über 10 Jahren Erfahrung im UI/UX-Design und Fokus auf AI-gestützte Entwicklung.": (
                "über 10 Jahre UI/UX-Erfahrung fließen in die Frontend-Arbeit ein: Figma-Umsetzung, "
                "Designsysteme und WCAG-2.2-AA-konforme Interfaces."
            )
        }
    )

    findings = _check_cv(cv)

    assert any("'Figma'" in finding and "10 years" in finding for finding in findings)
    assert any("'WCAG" in finding and "10 years" in finding for finding in findings)


def test_a_number_the_master_cv_never_states_is_caught():
    findings = _check_cv(_cv(**{"48 Befunde": "47 Befunde"}))

    assert "The number 47 does not appear in the master CV." in findings


def test_a_spelled_out_number_counts_as_that_number():
    assert _check_letter(LETTER.replace("sechs Rollen", "zwanzig Rollen")) == [
        "The number 20 does not appear in the master CV."
    ]


def test_a_number_moved_to_another_position_is_caught():
    cv = _cv(**{"- UI/UX für Web-Anwendungen": "- UI/UX für Web-Anwendungen, 48 Befunde"})

    findings = _check_cv(cv)

    assert len(findings) == 1
    assert "The number 48 is tied to 'Webdesigner — StarSoft SRL, Chisinau'" in findings[0]


def test_a_method_moved_to_another_employer_is_caught():
    cv = _cv(
        **{
            "- Aufbau und Pflege von Designsystemen und Komponentenbibliotheken in Figma": (
                "- Aufbau und Pflege von Designsystemen und WCAG-Audits in Figma"
            )
        }
    )

    findings = _check_cv(cv)

    assert len(findings) == 1
    assert findings[0].startswith("'WCAG' is tied to 'Senior UI/UX Designer — dilotec GmbH, Köln'")
    assert "CorLab" in findings[0]


def test_a_posting_skill_the_master_cv_lacks_is_caught_anywhere():
    cv = _cv(**{"Fokus auf AI-gestützte Entwicklung.": "Fokus auf Barrierefreiheit."})

    assert _check_cv(cv, posting_terms=["Barrierefreiheit", "React"]) == [
        "'Barrierefreiheit' does not appear in the master CV."
    ]


BA_TERMS = ["Business Analyst", "Digitale Plattformen", "Barrierefreiheit", "Services"]
BA_NAMES = ["Business Analyst Digitale Plattformen (m/w/d)", "Kontor Plattform Services GmbH"]


def test_posting_terms_inside_the_job_title_and_company_in_the_letter_pass():
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "mit großem Interesse habe ich Ihre Ausschreibung als Business Analyst Digitale "
        "Plattformen (m/w/d) bei der Kontor Plattform Services GmbH gelesen.",
    )

    assert check_letter(letter, MASTER, posting_terms=BA_TERMS, posting_names=BA_NAMES) == []


def test_a_posting_term_the_opening_claims_for_the_candidate_is_caught():
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "mit großem Interesse habe ich Ihre Ausschreibung als Business Analyst Digitale "
        "Plattformen gelesen. Mit Barrierefreiheit arbeite ich seit Jahren.",
    )

    assert check_letter(letter, MASTER, posting_terms=BA_TERMS, posting_names=BA_NAMES) == [
        "'Barrierefreiheit' does not appear in the master CV."
    ]


def test_a_posting_term_outside_the_opening_is_caught_wherever_it_stands():
    letter = LETTER.replace(
        "Davor war ich über zehn Jahre im UI/UX-Design tätig",
        "Barrierefreiheit liegt mir am Herzen. Davor war ich über zehn Jahre im UI/UX-Design tätig",
    )

    assert check_letter(letter, MASTER, posting_terms=BA_TERMS, posting_names=BA_NAMES) == [
        "'Barrierefreiheit' does not appear in the master CV."
    ]


POSTING_INTRO_TERMS = ["AdTech", "SaaS", "Remote", "React"]


def test_the_opening_may_describe_the_posting_in_its_own_terms():
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "mit großem Interesse habe ich Ihre Ausschreibung als Frontend Developer im AdTech-Bereich "
        "gelesen. Die Verbindung aus SaaS-Produkt und Remote-Arbeit ist eine Kombination, die mich "
        "besonders anspricht.",
    )

    assert _check_letter(letter, posting_terms=POSTING_INTRO_TERMS) == []


def test_the_openings_idioms_of_interest_describe_the_posting():
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "Ihre Ausschreibung hat mein Interesse geweckt, weil sie AdTech und SaaS verbindet. "
        "Als Unternehmen, das für Remote-Arbeit bekannt ist, interessiert mich Ihr Haus sehr.",
    )

    assert _check_letter(letter, posting_terms=POSTING_INTRO_TERMS) == []


def test_the_openings_claims_about_the_candidate_are_held_to_the_master_cv():
    claims = {
        "ich arbeite": "Mit AdTech arbeite ich täglich.",
        "ich beschäftige mich": "Das ist genau das, womit ich mich täglich beschäftige: AdTech.",
        "mein": "AdTech ist mein Schwerpunkt.",
        "ist mir vertraut": "AdTech ist mir aus dem Alltag vertraut.",
        "number": "Ich bringe 15 Jahre Erfahrung mit.",
    }
    for sentence in claims.values():
        letter = LETTER.replace(
            "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
            "mit großem Interesse habe ich Ihre Ausschreibung gelesen. " + sentence,
        )
        assert _check_letter(letter, posting_terms=POSTING_INTRO_TERMS) != [], sentence


def test_a_posting_term_in_the_corlab_paragraph_is_caught():
    letter = LETTER.replace(
        "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert und neu gestaltet.",
        "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert und für AdTech neu gestaltet.",
    )

    assert _check_letter(letter, posting_terms=POSTING_INTRO_TERMS) == [
        "'AdTech' does not appear in the master CV."
    ]


def test_a_posting_term_of_two_technologies_passes_when_the_master_cv_has_both():
    letter = LETTER.replace("mit Next.js, NestJS", "mit Next.js, React, NestJS")

    assert _check_letter(letter, posting_terms=["Next.js / React"]) == []
    assert _check_letter(letter, posting_terms=["Next.js/React"]) == []


def test_a_posting_term_with_a_parenthesized_part_is_held_part_by_part():
    letter = LETTER.replace("mit Next.js, NestJS", "mit Next.js, React, NestJS")

    assert _check_letter(letter, posting_terms=["Next.js (React)"]) == []

    letter = LETTER.replace("mit Next.js, NestJS", "mit Next.js, Vue, NestJS")

    assert _check_letter(letter, posting_terms=["Next.js (Vue)"]) == [
        "'Vue' does not appear in the master CV."
    ]


def test_a_posting_term_of_two_technologies_looks_for_the_one_the_master_cv_lacks():
    letter = LETTER.replace("mit Next.js, NestJS", "mit Next.js, Vue, NestJS")

    assert _check_letter(letter, posting_terms=["Next.js / Vue"]) == [
        "'Vue' does not appear in the master CV."
    ]
    # Without the missing part, the shared one is no finding.
    assert _check_letter(LETTER, posting_terms=["Next.js / Vue"]) == []


def test_a_title_term_used_as_a_claim_outside_the_title_is_still_caught():
    letter = LETTER.replace(
        "Davor war ich über zehn Jahre im UI/UX-Design tätig",
        "Davor war ich als Business Analyst und über zehn Jahre im UI/UX-Design tätig",
    )

    assert check_letter(letter, MASTER, posting_terms=BA_TERMS, posting_names=BA_NAMES) == [
        "'Business Analyst' does not appear in the master CV."
    ]


def test_a_job_title_is_also_recognised_by_its_core_before_the_qualifiers():
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "mit großem Interesse habe ich Ihre Ausschreibung als Software Engineer gelesen.",
    )

    findings = check_letter(
        letter,
        MASTER,
        posting_terms=["Software Engineer", "Barrierefreiheit"],
        posting_names=["Software Engineer (m/w/d) React / TypeScript", "Nordlicht Software GmbH"],
    )

    assert findings == []


def test_an_entry_heading_the_master_cv_does_not_have_is_caught():
    cv = _cv(**{"### Webdesigner — StarSoft SRL, Chisinau": "### Webdesigner — Pixel GmbH, Chisinau"})

    assert _check_cv(cv) == [
        "The entry 'Webdesigner — Pixel GmbH, Chisinau' matches no position or project in the master CV."
    ]


def test_an_employer_entry_that_mentions_the_project_is_caught():
    cv = _cv(
        **{
            "- UX/UI-Audit über 6 Rollen und 3 Sprachen: 48 Befunde": (
                "- UX/UI-Audit über 6 Rollen und 3 Sprachen: 48 Befunde, auch für die Kinderarztpraxis"
            )
        }
    )

    findings = _check_cv(cv)

    assert len(findings) == 1
    assert "mentions 'Website und Back Office" in findings[0]


def test_the_project_told_in_a_paragraph_about_an_employer_is_caught():
    letter = LETTER.replace(
        "entwerfe ich Prototypen für sechs Rollen.",
        "entwerfe ich Prototypen für sechs Rollen. Für eine Kinderarztpraxis habe ich eine "
        "Plattform mit Next.js gebaut.",
    )

    findings = _check_letter(letter)

    assert any("presents the project as work done for that employer" in f for f in findings)


def test_a_sentence_without_a_name_continues_the_position_before_it():
    letter = LETTER.replace(
        "entwerfe ich Prototypen für sechs Rollen.",
        "entwerfe ich Prototypen für sechs Rollen. Dort arbeite ich mit Next.js.",
    )

    findings = _check_letter(letter)

    assert len(findings) == 1
    assert findings[0].startswith("'Next.js' is tied to 'AI-native Product Designer")


def test_a_paragraph_opening_without_a_name_is_held_to_the_whole_master_cv():
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen. Ich arbeite mit React und Figma.",
    )

    assert _check_letter(letter) == []


def test_a_claim_of_years_the_master_cv_never_makes_is_caught():
    findings = _check_letter(LETTER.replace("über zehn Jahre", "über zwölf Jahre"))

    assert any("never claims 12 years" in finding for finding in findings)


def test_compound_spellings_count_as_the_same_skill():
    cv = _cv(
        **{
            "- Aufbau und Pflege von Designsystemen und Komponentenbibliotheken in Figma": (
                "- Aufbau von Design-Systemen und Komponentenbibliotheken mit Figma-Designs"
            )
        }
    )

    assert _check_cv(cv) == []


def test_a_term_inside_a_longer_word_is_not_a_mention():
    cv = _cv(**{"- UI/UX für Web-Anwendungen": "- UI/UX für Web-Anwendungen mit Reactive Forms"})

    assert _check_cv(cv) == []


def test_contact_details_and_the_posting_title_may_carry_their_own_numbers():
    cv = MASTER.replace("# Serghei Granici\n", "# Serghei Granici\n\n**Frontend Developer 3D**\n")
    cv = cv.replace("## Profil", "github.com/granici-42\n\n## Profil")

    findings = check_cv(
        cv, MASTER, posting_terms=[], allowed_text="GitHub: github.com/granici-42\nFrontend Developer 3D"
    )

    assert findings == []


def test_the_correction_lists_every_finding():
    correction = fact_check_correction(["first finding", "second finding"])

    assert correction.startswith("## Fact check")
    assert "- first finding" in correction
    assert "- second finding" in correction


def test_a_method_moved_to_the_other_project_inside_a_position_is_caught_in_the_cv():
    cv = _cv(**{"- Redesign auf Basis des Audits": "- Redesign auf Basis des Audits und WCAG-Audit"})

    findings = _check_cv(cv)

    assert len(findings) == 1
    assert findings[0].startswith(
        "'WCAG' is tied to 'AI-native Product Designer & Full-stack Developer — CorLab (Praktikum) "
        "› Staatliches Arzneimittelüberwachungssystem der Republik Moldau – Audit, Redesign und Umsetzung'"
    )
    assert "› Nationales Sportregister für ein Ministerium" in findings[0]


def test_a_method_moved_to_the_other_project_inside_a_position_is_caught_in_the_letter():
    letter = LETTER.replace(
        "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert und neu gestaltet.",
        "Das staatliche Arzneimittelüberwachungssystem habe ich mit einem WCAG-Audit geprüft.",
    )

    findings = _check_letter(letter)

    assert len(findings) == 1
    assert "'WCAG' is tied to" in findings[0]
    assert "› Staatliches Arzneimittelüberwachungssystem" in findings[0]


def test_the_letter_binds_a_sentence_to_a_system_by_its_name():
    """"Sportregister" and "Arzneimittelüberwachungssystem" each name their own system."""
    context = "Aktuell arbeite ich als AI-native Product Designer & Full-stack Developer bei CorLab."

    assert sentence_unit("Für ein Ministerium der Republik Moldau entwerfe ich ein nationales Sportregister.", context, MASTER) == (
        "Nationales Sportregister für ein Ministerium der Republik Moldau – Design und Entwicklung"
    )
    assert sentence_unit("Das staatliche Arzneimittelüberwachungssystem habe ich auditiert.", context, MASTER) == (
        "Staatliches Arzneimittelüberwachungssystem der Republik Moldau – Audit, Redesign und Umsetzung"
    )


def test_a_number_of_the_other_system_under_the_sportregister_is_caught_in_the_letter():
    letter = LETTER.replace(
        "entwerfe ich Prototypen für sechs Rollen.", "entwerfe ich Prototypen für sechs Rollen mit 48 Befunden."
    )

    findings = _check_letter(letter)

    assert len(findings) == 1
    assert findings[0].startswith("The number 48 is tied to")
    assert "› Nationales Sportregister" in findings[0]
    assert "only under 'AI-native Product Designer & Full-stack Developer — CorLab (Praktikum) › Staatliches Arzneimittelüberwachungssystem" in findings[0]


def test_a_method_of_the_other_system_under_the_arzneimittel_system_is_caught_in_the_letter():
    letter = LETTER.replace(
        "Das staatliche Arzneimittelüberwachungssystem habe ich auditiert",
        "Das staatliche Arzneimittelüberwachungssystem habe ich mit einem Cognitive Walkthrough auditiert",
    )

    findings = _check_letter(letter)

    assert len(findings) == 1
    assert findings[0].startswith("'Cognitive Walkthrough' is tied to")
    assert "› Staatliches Arzneimittelüberwachungssystem" in findings[0]
    assert "only under 'AI-native Product Designer & Full-stack Developer — CorLab (Praktikum) › Nationales Sportregister" in findings[0]


def test_a_word_with_an_inflected_form_elsewhere_names_no_system():
    """"Staatliches" in the second system's name is "staatlichen" in the first one's bullet, so it names neither."""
    assert _check_cv(MASTER) == []


def test_a_line_that_names_a_project_outranks_the_subheading_above_it():
    cv = _cv(
        **{
            "- Redesign auf Basis des Audits": (
                "- Redesign auf Basis des Audits\n"
                "- Für das Sportregister: Cognitive Walkthrough vor der Übergabe"
            )
        }
    )

    assert _check_cv(cv) == []


def test_a_sentence_about_the_position_as_a_whole_may_draw_on_all_its_projects():
    letter = LETTER.replace(
        "Aktuell arbeite ich als AI-native Product Designer & Full-stack Developer bei CorLab.",
        "Aktuell arbeite ich bei CorLab an Prototypen, WCAG-Audits und UX/UI-Audits.",
    )

    assert _check_letter(letter) == []


def test_the_head_of_a_project_compound_alone_does_not_mention_the_project():
    master = MASTER.replace(
        "- UI/UX für Web-Anwendungen", "- UI/UX für Web-Anwendungen und Printmedien für Unternehmen"
    ).replace(
        "## Ausbildung",
        "### CRM-Digest-Bot für ein Möbelunternehmen (Rumänien)\n\n_09/2026 – heute_\n\n"
        "- Telegram-Bot für Berichte aus dem CRM\n\n## Ausbildung",
    )

    assert check_cv(master, master, posting_terms=[]) == []


def test_posting_terms_in_the_company_sentence_of_an_unsolicited_letter_pass():
    sentence = "Die Kontor Plattform Services GmbH sorgt für Barrierefreiheit in digitalen Plattformen."
    letter = LETTER.replace(
        "mit großem Interesse habe ich Ihre Ausschreibung gelesen.",
        "ich bewerbe mich initiativ. " + sentence,
    )

    assert check_letter(letter, MASTER, posting_terms=BA_TERMS, posting_names=BA_NAMES) == []


THREE_SYSTEMS_MASTER = """# Serghei Granici

## Berufserfahrung

### AI-native Product Designer & Full-stack Developer — CorLab (Praktikum)

_05/2026 – heute_

**Nationales Sportregister für ein Ministerium der Republik Moldau – Design und Entwicklung:**

- Cognitive Walkthrough und WCAG-2.2-AA-Audit vor der Umsetzung

**Staatliches Arzneimittelüberwachungssystem der Republik Moldau – Audit, Redesign und Umsetzung:**

- UX/UI-Audit über 6 Rollen

**Website und Back Office für eine Kinderarzt- und Ernährungspraxis (Moldau) – Fullstack-Plattform:**

- Öffentliche Website in drei Sprachen mit eigenem CMS und Back Office
- Online-Zahlung (maib Checkout) und Terminbuchung (Calendly)
- Tech-Stack: Next.js 16, NestJS 11, Prisma 7, PostgreSQL 16
"""
ARZTPRAXIS = (
    "Für eine Arztpraxis habe ich eine Plattform mit eigenem CMS, Online-Zahlung und Terminbuchung "
    "gebaut – Next.js, NestJS, Prisma und PostgreSQL."
)


def _corlab_letter(*sentences):
    return (
        "Sehr geehrte Damen und Herren,\n\nmit großem Interesse habe ich Ihre Ausschreibung gelesen."
        "\n\nAktuell verantworte ich bei CorLab Projekte komplett selbst. "
        + " ".join(sentences)
        + "\n\nMit freundlichen Grüßen\nSerghei Granici"
    )


def test_the_third_corlab_system_is_its_own_unit():
    terms = ["Next.js", "PostgreSQL", "WCAG"]

    assert check_letter(_corlab_letter(ARZTPRAXIS), THREE_SYSTEMS_MASTER, posting_terms=terms) == []
    findings = check_letter(
        _corlab_letter(ARZTPRAXIS.replace("gebaut", "gebaut und einen WCAG-2.2-AA-Audit durchgeführt")),
        THREE_SYSTEMS_MASTER,
        posting_terms=terms,
    )
    assert findings and all("› Website und Back Office" in finding for finding in findings), findings


def test_a_shared_adjective_ending_names_no_other_system():
    """"Öffentliche" in the third system's bullet is not "staatliches" in the second one's name."""
    master = THREE_SYSTEMS_MASTER.replace("- UX/UI-Audit über 6 Rollen", "- UX/UI-Audit über 6 Rollen, 3 Sprachen")

    assert check_cv(master, master, posting_terms=[]) == []
