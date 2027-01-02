// SPDX-License-Identifier: AGPL-3.0-only
// The four groups are the archive prefix of the frontispiece.
#import "pairing.typ": legible
#set page(width: 180mm, height: 245mm, margin: 13mm, fill: rgb("#cf3023"),
  header: none, footer: none, numbering: none)
#set text(font: legible.heading, fill: rgb("#fffaf0"))
#set par(leading: 0pt, spacing: 0pt)
#set block(spacing: 0pt)
#align(right)[
  #text(size: 51pt, tracking: -1.6pt)[Phototek]
  #v(3.2mm)
  #text(size: 18pt)[From Camera Card to Exhibition Print]
  #v(14mm)
  #for (i, code) in ("d8a7", "699e", "7229", "2edb").enumerate() [
    #text(size: 24pt, tracking: 1.8pt, number-type: "lining")[#code]#h(i * 19mm)
    #v(4.5mm)
  ]
]
#v(1fr)
#text(size: 11pt)[Alexandre Dulaunoy] #h(1fr) #text(font: legible.body, size: 13pt, style: "italic")[A field manual]
