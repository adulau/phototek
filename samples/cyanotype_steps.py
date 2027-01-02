# SPDX-License-Identifier: AGPL-3.0-only
"""Regenerate both printable A5 test sheets with python3 -m samples.cyanotype_steps."""

from pathlib import Path

from PIL import Image
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from extensions.pdf import cyanotype_negative, mirror_page, pdf_image


def write_steps(mirror):
    output = Path(__file__).with_name("cyanotype-steps-mirrored.pdf" if mirror else "cyanotype-steps.pdf")
    pdf = Canvas(str(output), pagesize=(210 * mm, 148 * mm), invariant=1)
    pdf.setTitle("Phototek | Cyanotype negative strength test" + (" (mirrored)" if mirror else ""))
    pdf.setAuthor("Phototek")
    if mirror:
        mirror_page(pdf, 210 * mm)
    pdf.setFillGray(0)
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawString(10 * mm, 133 * mm, "Phototek")
    pdf.setFont("Helvetica", 15)
    pdf.drawString(41 * mm, 133 * mm, "Cyanotype negative test")
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawRightString(200 * mm, 133 * mm, "A5   /   21 STEPS")
    pdf.setLineWidth(0.7)
    pdf.line(10 * mm, 129 * mm, 200 * mm, 129 * mm)

    left, width = 28 * mm, 172 * mm
    pdf.setFont("Helvetica-Bold", 7)
    pdf.drawString(10 * mm, 123 * mm, "Strength")
    for step in range(21):
        pdf.drawCentredString(left + (step + 0.5) * width / 21, 123 * mm, f"{step * 5}%")

    # Run an evenly spaced positive ramp through the same curve as a photo.
    ramp = Image.frombytes("L", (21, 1), bytes(round(i * 255 / 20) for i in range(21)))
    for row, factor in enumerate((1, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 2, 2.5, 3)):
        y = (114 - 8 * row) * mm
        negative, _ = cyanotype_negative(ramp, factor)
        strip = negative.resize((21 * 96, 72), Image.Resampling.NEAREST)
        pdf.drawImage(pdf_image(strip, lossless=True), left, y, width, 6 * mm)
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(10 * mm, y + 1.8 * mm, f"{factor:.2f}")

    pdf.line(10 * mm, 22 * mm, 200 * mm, 22 * mm)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(10 * mm, 16 * mm, "Columns show original brightness, from black (0%) to white (100%).")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(10 * mm, 11 * mm,
                   "Keep film, ink and exposure fixed. After drying, pick the row with the most distinct tones from deep blue to paper white.")
    pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    write_steps(mirror=False)
    write_steps(mirror=True)
