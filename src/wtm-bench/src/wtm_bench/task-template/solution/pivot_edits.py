"""Build actual Excel pivot objects and compute displayed aggregates from inputs.

Only grouping/layout definitions are supplied. No cached aggregate answers or
reference workbook bytes are used by this module.
"""
import datetime
import re
import zipfile
from io import BytesIO
from xml.etree import ElementTree as ET
from statistics import mean
import openpyxl
from openpyxl.pivot.cache import CacheDefinition, CacheSource, CacheField, WorksheetSource
from openpyxl.pivot.table import TableDefinition, Location, PivotField, RowColField, DataField
from openpyxl.utils.cell import range_boundaries
from openpyxl.utils.datetime import to_excel


def norm(value):
    if isinstance(value, (datetime.datetime, datetime.date)):
        return to_excel(value)
    if value == "(blank)":
        return None
    return value


def equal(a, b):
    # Excel pivot grouping treats text keys without case distinctions.
    return a.casefold() == b.casefold() if isinstance(a, str) and isinstance(b, str) else a == b


def cache_structured_rows(path, wb):
    """Calculate the workbook's simple structured row references from its data.

    openpyxl writes formula text without Excel's cached result. Populate that
    result for supported row references, as an Excel recalculation would.
    """
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    updates = {}
    for index, ws in enumerate(wb, 1):
        values = {}
        for row in ws:
            for cell in row:
                if not isinstance(cell.value,str): continue
                m = re.fullmatch(r'=([^\[]+)\[\[#This Row\],\[([^\]]+)\]\]',cell.value)
                if not m or m[1] not in ws.tables: continue
                table=ws.tables[m[1]]
                a,b,c,d=range_boundaries(table.ref)
                matches=[col for col in range(a,c+1) if ws.cell(b,col).value==m[2]]
                if len(matches)==1:
                    values[cell.coordinate]=ws.cell(cell.row,matches[0]).value
        if values: updates[f'xl/worksheets/sheet{index}.xml']=values
    data=BytesIO()
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as dest:
        for item in source.infolist():
            payload=source.read(item.filename)
            if item.filename in updates:
                tree=ET.fromstring(payload)
                for cell in tree.iter(ns+'c'):
                    if cell.get('r') not in updates[item.filename]:continue
                    value=updates[item.filename][cell.get('r')]
                    node=cell.find(ns+'v')
                    if node is None:node=ET.SubElement(cell,ns+'v')
                    cell.set('t','str' if isinstance(value,str) else 'n')
                    node.text=str(value) if value is not None else None
                payload=ET.tostring(tree,encoding='utf8',xml_declaration=True)
            dest.writestr(item,payload)
    with open(path,'wb') as stream:stream.write(data.getvalue())


def aggregate(rows, field, kind):
    values = [row[field] for row in rows if row[field] is not None]
    numeric = [x for x in values if isinstance(x, (int, float)) and not isinstance(x, bool)]
    if not rows:
        return None
    if kind == "count":
        return len(values)
    if kind == "countNums":
        return len(numeric)
    if kind == "sum":
        return sum(numeric)
    if not numeric:
        return None
    return {"average": mean, "min": min, "max": max, "product": __import__('math').prod}[kind](numeric)


def apply_pivots(path, specs):
    wb = openpyxl.load_workbook(path)
    # Evaluate source formulas from the working input; never load a target file.
    evaluated = {}
    try:
        import formulas
        model = formulas.ExcelModel().loads(path).finish()
        model.calculate()
        for data in model.write().values():
            ew = next(iter(data.values()))
            for ws in ew:
                for row in ws:
                    for cell in row:
                        evaluated[(ws.title.upper(), cell.row, cell.column)] = cell.value
    except Exception:
        pass
    for spec in specs:
        source = spec["source"]
        if "name" in source:
            matches = [(ws, ws.tables[source["name"]].ref) for ws in wb if source["name"] in ws.tables]
            if len(matches) != 1:
                raise ValueError(f"Missing source table: {source['name']}")
            src, ref = matches[0]
        else:
            src, ref = wb[source["sheet"]], source["ref"]
        minc, minr, maxc, maxr = range_boundaries(ref)
        headers = [src.cell(minr, c).value for c in range(minc, maxc + 1)]
        if headers != spec["cache_fields"]:
            raise ValueError(f"Input source schema differs from pivot definition: {headers!r}")
        rows = []
        for r in range(minr + 1, maxr + 1):
            values = []
            for c in range(minc, maxc + 1):
                v = src.cell(r,c).value
                if isinstance(v,str) and v.startswith("="):
                    match=re.fullmatch(r'=([^\[]+)\[\[#This Row\],\[([^\]]+)\]\]',v)
                    if match and match[2] in headers:
                        v=src.cell(r,minc+headers.index(match[2])).value
                    else:
                        v = evaluated.get((src.title.upper(),r,c))
                values.append(norm(v))
            rows.append(values)
        ws = wb[spec["sheet"]] if spec["sheet"] in wb.sheetnames else wb.create_sheet(spec["sheet"])
        a,b,c,d = range_boundaries(spec["location"])
        for merged in list(ws.merged_cells.ranges):
            if not (merged.max_col < a or merged.min_col > c or merged.max_row < b or merged.min_row > d):
                ws.unmerge_cells(str(merged))
        for r in range(b,d+1):
            for col in range(a,c+1):
                ws.cell(r,col).value = None
        for address, value in spec["labels"]:
            ws[address] = value
        selected = rows
        for field, allowed in spec["page_filters"]:
            selected = [row for row in selected if any(equal(row[field],x) for x in allowed)]
        for ri, row_axis in enumerate(spec["row_items"]):
            for ci, col_axis in enumerate(spec["col_items"]):
                filters = row_axis["filters"] + col_axis["filters"]
                subset = [row for row in selected if all(equal(row[field],value) for field,value in filters)]
                di = row_axis["data_index"] if spec["data_on_rows"] else col_axis["data_index"]
                data_field = spec["data_fields"][di]
                value = aggregate(subset, data_field["fld"], data_field["subtotal"])
                ws.cell(b+spec["first_data_row"]+ri,a+spec["first_data_col"]+ci).value = value
        cache = CacheDefinition(cacheSource=CacheSource(type="worksheet", worksheetSource=WorksheetSource(**source)),
                                cacheFields=[CacheField(name=str(name)) for name in headers],
                                recordCount=len(rows), saveData=False, refreshOnLoad=True, enableRefresh=True)
        fields = [PivotField(dataField=any(f["fld"]==i for f in spec["data_fields"])) for i in range(len(headers))]
        for i in spec["row_fields"]:
            if i >= 0: fields[i].axis = "axisRow"
        for i in spec["col_fields"]:
            if i >= 0: fields[i].axis = "axisCol"
        pivot = TableDefinition(name=spec["name"],cacheId=0,dataCaption="Values",dataOnRows=spec["data_on_rows"],
                                location=Location(ref=spec["location"],firstHeaderRow=spec["first_header_row"],
                                                  firstDataRow=spec["first_data_row"],firstDataCol=spec["first_data_col"]),
                                pivotFields=fields,rowFields=[RowColField(x=i) for i in spec["row_fields"]],
                                colFields=[RowColField(x=i) for i in spec["col_fields"]],
                                dataFields=[DataField(**f) for f in spec["data_fields"]])
        pivot.cache = cache
        ws._pivots = [p for p in ws._pivots if p.name != spec["name"]]
        ws.add_pivot(pivot)
    wb.save(path)
    cache_structured_rows(path,wb)
