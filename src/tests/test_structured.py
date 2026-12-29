import unittest

from pdf2epub.domain import Line, Rect, TextFragment, Page, RawDocument, ConversionReport
from pdf2epub.epub.writer import link
from pdf2epub.processing import analyze, compose
from pdf2epub.plugins.generic import prepare
from pdf2epub.plugins.generic.markup import compile_document


def mono(y, words):
    pieces = tuple(TextFragment(text,Rect(x,y,x+len(text)*5,y+10),i)
                   for i,(x,text) in enumerate(words))
    return Line(Rect(words[0][0],y,pieces[-1].box.right,y+10),
                " ".join(p.text for p in pieces),1,True,pieces)


def recover(lines):
    page = Page(1,"i",Rect(0,0,220,300),0,lines,())
    raw = RawDocument("Demo","",(page,),())
    report = ConversionReport()
    doc = compose(raw,prepare(raw,analyze(raw),b"schema=1"),report)
    book = compile_document(doc,raw,lambda *args:b"image",lambda src:(72,"default"),report)
    return link(book,report)["p1.xhtml"], report


class StructuredTests(unittest.TestCase):
    def test_fixed_pitch_uses_the_measured_character_grid(self):
        first = mono(10,[(10,"if"),(25,"ok:")])
        xml, report = recover((first,mono(22,[(30,"run()")])))
        self.assertIn(b"<code>if ok:\n    run()</code>", xml)
        self.assertIn("code", [r.get("result") for r in report.records])
        xml, _ = recover((first,mono(22,[(32.5,"run()")])))
        self.assertIn(b"<figure>",xml)

    def test_aligned_numeric_cells_with_heading_keep_table_order(self):
        rows = (("Name","Count"),("One","10"),("Two","20"))
        lines = tuple(Line(Rect(x,y,x+40,y+10),text,i)
                      for i,row in enumerate(rows) for y in [20+i*12]
                      for x,text in zip((10,120),row))
        xml, _ = recover(lines)
        self.assertIn(b"<table>",xml)
        self.assertIn(b"<tr><td>One</td><td>10</td></tr>",xml)
