"""Regenerate the fictional acceptance workbook and its reviewed default-ranking key."""

import csv
import random
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

OUT = Path(__file__).resolve().parent
# The ranking key is intentionally independent of the CRM implementation.
# Name, business type, kW, expected category, expected opportunity score.
CASES = [
    ("Mira Saleem", "textile factory", 300, "Industrial", 99),
    ("Azlan Masood", "manufacturing", 160, "Industrial", 92),
    ("Hiba Waseem", "ceramics plant", 95, "Industrial", 81),
    ("Salma Umar", "foundry", 55, "Industrial", 77),
    ("Imran Sadiq", "factory", 25, "Industrial", 68),
    ("Taha Karim", "hotel", 180, "Commercial", 89),
    ("Ifrah Latif", "hospital", 80, "Commercial", 78),
    ("Sana Ashraf", "school", 45, "Commercial", 65),
    ("Raza Mir", "office", 20, "Commercial", 65),
    ("Nadia Yamin", "mall", 12, "Commercial", 52),
    ("Dua Sami", "residential", 110, "Residential", 63),
    ("Umer Nadeem", "house", 25, "Residential", 45),
    ("Sara Naveed", "home", 15, "Residential", 39),
    ("Haris Waqar", "apartment", 9, "Residential", 26),
    ("Tooba Haroon", "villa", 5, "Residential", 26),
    ("Ahsan Zia", "bakery", 60, "Small business", 53),
    ("Maria Nisar", "boutique", 22, "Small business", 44),
    ("Nabil Riaz", "salon", 13, "Small business", 31),
    ("Zara Munir", "cafe", 8, "Small business", 25),
    ("Samir Javed", "workshop", 4, "Small business", 25),
]
TIERS = {"Industrial": 1, "Commercial": 1, "Residential": 2, "Small business": 3}


def generate():
    cases = list(CASES)
    random.Random(7361).shuffle(cases)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Mixed opportunities"
    sheet.append(["SkyWave Energy • Fictional acceptance data"])
    sheet.append(
        [
            "Name",
            "Company",
            "Business type",
            "Email",
            "Phone",
            "Category",
            "Capacity kW",
            "Monthly kWh",
            "Estimated value",
            "Requirements",
        ]
    )
    for i, (name, business, kw, category, score) in enumerate(cases):
        sheet.append(
            [
                name,
                "" if category == "Residential" else f"Sample {business.title()} {i + 1:02}",
                business,
                f"acceptance-{i + 1:02}@example.invalid",
                f"+121255501{i:02}",
                None,
                kw,
                kw * 100,
                kw * 75000,
                "Rooftop solar and monitoring.",
            ]
        )
    sheet.freeze_panes = "A3"
    sheet.auto_filter.ref = "A2:J22"
    for cell in sheet[2]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="195744")
    for col, width in zip("ABCDEFGHIJ", (23, 30, 23, 36, 20, 20, 15, 18, 20, 38)):
        sheet.column_dimensions[col].width = width
    workbook.save(OUT / "phase1-mixed-leads.xlsx")
    ordered = sorted(cases, key=lambda case: (TIERS[case[3]], -case[4], -case[2]))
    with (OUT / "phase1-expected-ranking.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(("rank", "name", "category", "tier", "score", "priority", "confidence"))
        for i, (name, _, kw, category, score) in enumerate(ordered, 1):
            writer.writerow(
                (
                    i,
                    name,
                    category,
                    TIERS[category],
                    score,
                    "High" if score >= 60 else "Medium" if score >= 35 else "Low",
                    "High",
                )
            )


if __name__ == "__main__":
    generate()
