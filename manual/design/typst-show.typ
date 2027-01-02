// SPDX-License-Identifier: AGPL-3.0-only
#set document(title: [$title$ — $subtitle$], author: "$author$")
#let red = rgb("#bc2b1d")
#import "design/pairing.typ": legible
#let imprint(body) = text(font: legible.heading, size: 8pt, fill: red, body)
#let worksheet(fields) = {
  v(4mm)
  for field in fields {
    block(height: 9.5mm, width: 100%, spacing: 0pt, inset: (top: 2mm),
      stroke: (bottom: 0.4pt + luma(155)), imprint(field))
  }
}
#set text(lang: "en", font: legible.body, size: 9.8pt, fill: rgb("#151515"))

#include "design/cover.typ"
#pagebreak()
#set page(width: 180mm, height: 245mm, margin: 12mm, numbering: none)
#v(1fr)
#image("plates/L1000713.jpg", width: 100%, alt: "Fog draws a fading line of trees across a still lake.")
#v(3mm)
#align(right)[
  #imprint[L1000713.DNG] \
  #text(size: 9pt)[Leica M11 Monochrom, 50 mm \ 21 November 2026]
]
#v(1fr)
#pagebreak()

#set page(margin: (left: 34mm, right: 16mm, top: 16mm, bottom: 20mm),
  background: context {
    let n = counter(page).get().first()
    let h = query(heading.where(level: 1)).filter(it => it.location().page() <= n)
    place(left + top, dx: 9mm, dy: 16mm,
      rotate(-90deg, reflow: true, text(font: legible.heading, size: 11pt)[
        #text(fill: red)[Phototek] #if h.len() > 0 { h.last().body }
      ]))
  },
  footer: context [
    #h(1fr) #text(font: legible.heading, size: 8pt)[#counter(page).display("1")]
  ])
#set par(leading: .59em, spacing: .78em)
#set heading(numbering: "1")
#show heading.where(level: 1): it => {
  pagebreak(weak: true)
  block(above: 0pt, below: 6mm, sticky: true)[
    #if it.numbering != none {
      imprint(context {
        let n = counter(heading).get().first()
        if n < 10 { "0" }
        str(n)
      })
      h(3mm)
    }
    #text(font: legible.heading, size: 22pt, weight: "regular", tracking: -0.5pt, it.body)
  ]
}
#show heading.where(level: 2): it => block(above: 5mm, below: 2mm, sticky: true,
  text(font: legible.heading, size: 11pt, weight: "regular", fill: red, it.body))
#show heading.where(level: 3): it => block(above: 4mm, below: 1.5mm, sticky: true,
  text(font: legible.heading, size: 9.6pt, weight: "bold", it.body))
#show link: set text(fill: red)
#show raw: set text(font: "DejaVu Sans Mono", size: 8.1pt)
#show raw.where(block: true): set block(fill: none, radius: 0pt,
  stroke: (left: 0.6pt + red), inset: (x: 8pt, y: 3pt), breakable: false)
#show figure.caption: set text(font: legible.heading, size: 8pt)
#set figure(gap: 2mm, numbering: none)
#show table: set text(font: legible.heading, size: 8.5pt)
#show outline.entry: set text(size: 13pt)
#show outline.entry: set block(above: 3mm)
#set outline.entry(fill: none)
#outline(title: [Contents], depth: 1, indent: 0pt)
#v(1fr)
#imprint[Colophon] \
#text(size: 10pt)[
  Text and photographs by Alexandre Dulaunoy. Set in Lexend for headings and Literata for reading, following the “legible” pairing in Stephen Waits’ #link("https://typst.app/universe/package/tasteful-pairings/")[Tasteful Pairings]. Commands are set in DejaVu Sans Mono. The sixteen characters on the cover identify the photograph opposite in the archive.
]

// Justify chapter prose while preserving display typography and code spacing.
#set par(justify: true)
#show heading: set par(justify: false)
#show raw.where(block: true): set par(justify: false)
#show figure.caption: set par(justify: false)
#show table: set par(justify: false)
