// SPDX-License-Identifier: AGPL-3.0-only
// Exhibition wiring plate. All coordinates refer to the 164 mm drawing.
#import "pairing.typ": legible
#set page(width: 164mm, height: 171mm, margin: 0mm, fill: white)
#let red = rgb("#bf2c1c")
#let ink = rgb("#191918")
#let grey = rgb("#e3e1dc")
#let steel = gradient.linear(rgb("#999995"), rgb("#f4f3ef"), rgb("#b7b6b3"), angle: 90deg)
#set text(font: legible.heading, size: 9pt, fill: ink)
#set par(leading: 0.45em)
#let at(x, y, body) = place(top + left, dx: x * 1mm, dy: y * 1mm, body)
#let bar(x, y, w, h, fill: ink, r: 0) = at(x, y, rect(width: w * 1mm, height: h * 1mm,
  fill: fill, radius: r * 1mm, stroke: none))
#let disc(x, y, r, fill) = at(x - r, y - r, circle(radius: r * 1mm, fill: fill))
#let wire(x, y, ..points, temporary: false, color: red) = at(x, y, curve(
  ..points.pos().map(p => curve.line((p.at(0) * 1mm, p.at(1) * 1mm))),
  stroke: (paint: color, thickness: 1.15pt, dash: if temporary { "dashed" } else { "solid" })))
#let note(x, y, body) = at(x, y, text(fill: red, size: 9.5pt, body))
#let stage(y, n, title, copy) = {
  bar(0, y, 56, .22)
  note(0, y + 3, n)
  at(0, y + 10, text(size: 17pt, tracking: -.3pt, title))
  at(0, y + 21, block(width: 55mm, text(font: legible.body, copy)))
}

#stage(1, "01", "In the studio", [
  Check the sequence, then copy the entire *Gallery* folder to a USB drive.
])
#stage(55, "02", "At the player", [
  Copy *Gallery* to the Pi’s home folder on the microSD card. Eject the drive. The show runs offline.
])
#stage(113, "03", "On the wall", [
  Connect HDMI0. Turn on the screen and select its HDMI input before starting the Pi.
])

// Studio laptop, four contact prints and a removable drive.
#bar(76, 2, 55, 35, r: 1.5)
#bar(77.5, 3.5, 52, 32, fill: white)
#at(79, 5, text(size: 8pt, fill: red)[Phototek #text(fill: ink)[Contact sheet]])
#for (i, id) in ("1082", "1035", "0713", "0228").enumerate() {
  at(85 + calc.rem(i, 2) * 19, 10 + calc.floor(i / 2) * 12.5,
    image("../plates/L100" + id + ".jpg", width: 17mm))
}
#bar(70, 37, 67, 2.2, fill: steel, r: .7)
#bar(98, 37, 11, .8, fill: luma(130))
#wire(132, 28, (0, 0), (16, 0), (16, 8), temporary: true)
#bar(143.5, 34, 9, 15, fill: ink, r: 1.5)
#disc(148, 37, .9, white)
#bar(145, 49, 6, 5, fill: steel)
#for x in (146, 149) { bar(x, 51, 1, 1.4) }
#note(136, 21, "USB")
#wire(148, 54, (0, 0), (0, 8), (-7, 8), temporary: true)
#at(139, 60.5, polygon(fill: red, (0mm, 1.5mm), (3mm, 0mm), (3mm, 3mm)))

// Raspberry Pi 5 seen from above, with the two live connectors below.
#bar(87, 55, 49, 34, fill: rgb("#444643"), r: 2)
#for x in (89, 123) {
  for y in (57, 87) { disc(x, y, 1.1, steel); disc(x, y, .65, white) }
}
#bar(91, 56, 30, 2.9)
#for i in range(20) {
  for y in (56.8, 58) { disc(91.8 + i * 1.5, y, .32, grey) }
}
#for y in (56.5, 67, 78) {
  bar(127, y, 11, 9, fill: steel, r: .4)
  bar(137, y + .5, 1.2, 8)
}
#bar(84, 69, 3, 7, fill: ink)
#bar(91, 62, 28, 19, fill: steel, r: .8)
#for i in range(14) { bar(91.6, 62.6 + i * 1.3, 27, .45, fill: luma(105)) }
#disc(101, 71.5, 8.4, ink)
#for i in range(9) {
  at(100.2, 64.5, rotate(40deg * i, origin: center + horizon, box(width: 1.6mm, height: 14mm,
    rect(width: 1.6mm, height: 5mm, fill: luma(107), radius: .75mm))))
}
#disc(101, 71.5, 2.8, steel)
#for x in (92, 111.5) { bar(x, 85, 5, 4.5, fill: steel) }
#bar(101, 85, 5, 4.5, fill: red)
#note(61, 55, "Raspberry Pi 5")
#at(63, 70.7, text(size: 9pt)[microSD])
#bar(78, 72, 5, .15)

// Power and video. Solid lines stay connected throughout the show.
#bar(64, 87, 15, 13, fill: grey, r: 2)
#for y in (91, 95) { bar(61, y, 3, 1, fill: ink) }
#wire(79, 93.5, (0, 0), (15.5, 0), (15.5, -4), color: ink)
#bar(93, 89.5, 3, 3)
#at(63, 103, text(size: 9pt)[27 W USB-C])
#wire(103.5, 90, (0, 0), (0, 11), (11, 11), (11, 21))
#bar(102, 89.5, 3, 4, fill: red)
#bar(112, 110, 5, 4, fill: red)
#note(108, 94, "HDMI0")
#note(119, 104, "micro HDMI to HDMI")

// A 3:2 photograph fitted, uncropped, to a 16:9 panel.
#bar(72, 114, 85, 48, r: .7)
#at(80.75, 115.5, image("../plates/L1000713.jpg", width: 67.5mm))
#disc(154, 160.7, .33, white)
#bar(111, 162, 7, 5, fill: steel)
#bar(100, 167, 29, 1, fill: ink, r: .3)
#wire(152, 162, (0, 0), (0, 5), (10, 5), color: ink)
#at(131.5, 165.2, text(size: 9pt)[Power])
