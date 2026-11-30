"""Constants shared by the API and the (torch-based) inference engine."""

# Bethesda lesion-stage scale, least to most severe
STAGE_SCALE = ["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"]
STAGE_NAMES = {
    "NILM": "Negative for intraepithelial lesion or malignancy",
    "ASCUS": "Atypical squamous cells of undetermined significance",
    "LSIL": "Low-grade squamous intraepithelial lesion",
    "ASCH": "Atypical squamous cells, cannot exclude HSIL",
    "HSIL": "High-grade squamous intraepithelial lesion",
    "SCC": "Squamous cell carcinoma (suspected)",
}
STAGE_TO_GRADE = {"NILM": "normal", "ASCUS": "low_grade", "LSIL": "low_grade",
                  "ASCH": "high_grade", "HSIL": "high_grade", "SCC": "high_grade"}
