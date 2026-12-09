"""AI report text and the HL7 ORU^R01 result message."""

from app.services import report

PROBS = {"glioma": 0.10, "meningioma": 0.78, "pituitary": 0.07, "notumor": 0.05}


def make_oru(findings="Model: test", impression="Findings suggestive of Meningioma."):
    return report.build_oru("PT-1", "DOE^JANE", "ACC-1", "1.2.3", findings, impression, 60.6, "high")


def test_report_names_the_finding_and_carries_disclaimer():
    findings, impression = report.build_report("meningioma", PROBS, 0.78, "test", 60.6, "high")
    assert "Meningioma: 78.0%" in findings
    assert impression.startswith("Findings suggestive of Meningioma")
    assert "Not a diagnosis" in impression


def test_no_tumor_report():
    _, impression = report.build_report("notumor", {"notumor": 0.97, "glioma": 0.03}, 0.97, "test", 5.0, "low")
    assert impression.startswith("No tumor detected")


def test_low_confidence_is_flagged_in_report():
    _, impression = report.build_report("pituitary", {"pituitary": 0.45, "notumor": 0.55}, 0.45, "test", 40.2, "medium")
    assert "Low model confidence" in impression


def test_oru_structure():
    segments = make_oru().split("\r")
    assert [s.split("|")[0] for s in segments] == ["MSH", "PID", "OBR", "ZDS", "OBX", "OBX", "OBX", "OBX"]
    msh = segments[0].split("|")
    assert msh[8] == "ORU^R01"
    assert msh[11] == "2.5"


def test_oru_carries_patient_accession_study_and_urgency():
    oru = make_oru()
    assert "PID|1||PT-1||DOE^JANE" in oru
    assert "|ACC-1|" in oru
    assert "ZDS|1.2.3^" in oru
    assert "OBX|3|NM|URGENCY^Urgency Score||60.6|" in oru
    assert "OBX|4|ST|URGENCYLVL^Urgency Level||high|" in oru


def test_free_text_is_hl7_escaped():
    # A stray "|" or newline in free text would otherwise break the message structure
    oru = make_oru(findings="line one\nline | two ^ three")
    obx1 = next(s for s in oru.split("\r") if s.startswith("OBX|1|"))
    assert "line one\\.br\\line \\F\\ two \\S\\ three" in obx1
    assert len(obx1.split("|")) == 12  # field count unchanged by the free text
