"""Oracle editing primitives: formulas, headings, charts, and formatting rules.

Recipes describe edits, never workbook bytes or cached answer values. All chart
series and formulas reference the input workbook's own data.
"""
import openpyxl
import openpyxl.chart as charts
from openpyxl.chart.data_source import AxDataSource, NumDataSource, NumRef, StrRef
from openpyxl.chart.series import Series, XYSeries, SeriesLabel
from openpyxl.formatting.rule import Rule
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.xml.functions import fromstring


def make_chart(spec):
    chart = getattr(charts, spec["type"])()
    for key, value in spec["attributes"].items():
        setattr(chart, key, value)
    if spec.get("title"):
        chart.title = spec["title"]
    for i, series_spec in enumerate(spec["series"]):
        series = XYSeries(idx=i, order=i) if spec["type"] == "ScatterChart" else Series(idx=i, order=i)
        for key in ("val", "xVal", "yVal"):
            if series_spec.get(key):
                source_type = AxDataSource if key == "xVal" else NumDataSource
                setattr(series, key, source_type(numRef=NumRef(f=series_spec[key])))
        if series_spec.get("cat_num"):
            series.cat = AxDataSource(numRef=NumRef(f=series_spec["cat_num"]))
        elif series_spec.get("cat_str"):
            series.cat = AxDataSource(strRef=StrRef(f=series_spec["cat_str"]))
        if series_spec.get("title_ref"):
            series.tx = SeriesLabel(strRef=StrRef(f=series_spec["title_ref"]))
        elif series_spec.get("title"):
            series.tx = SeriesLabel(v=series_spec["title"])
        chart.series.append(series)
    for child in spec.get("combined", []):
        other = make_chart(child)
        if hasattr(other, "y_axis"):
            other.y_axis.axId = 200
        chart += other
    return chart


def apply_edits(path, recipe):
    wb = openpyxl.load_workbook(path)
    for name in recipe.get("new_sheets", []):
        if name not in wb.sheetnames:
            wb.create_sheet(name)
    for sheet, address, value in recipe.get("cells", []):
        ws = wb[sheet]
        for merged in list(ws.merged_cells.ranges):
            if address in merged and address != merged.start_cell.coordinate:
                ws.unmerge_cells(str(merged))
        ws[address] = value
    for spec in recipe.get("charts", []):
        wb[spec["sheet"]].add_chart(make_chart(spec), spec["anchor"])
    for spec in recipe.get("conditional_formatting", []):
        rule = Rule.from_tree(fromstring(spec["rule_xml"]))
        if spec.get("style_xml"):
            rule.dxf = DifferentialStyle.from_tree(fromstring(spec["style_xml"]))
        rule.dxfId = None
        wb[spec["sheet"]].conditional_formatting.add(spec["range"], rule)
    wb.save(path)
