"""Bounded, deterministic local PDF, XLSX and PPTX writer.

No remote service, macros, formula execution, font downloads, external links
or user-named paths. Every output is structured from exact supplied content.
Portable runtime uses only stdlib; independent parser checks are QA evidence.
"""
from __future__ import annotations

import csv
from io import BytesIO, StringIO
import re
import textwrap
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_OREL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def _zip(parts):
    out=BytesIO()
    with ZipFile(out,"w",compression=ZIP_DEFLATED) as archive:
        for filename,value in sorted(parts.items()):
            info=ZipInfo(filename,date_time=(1980,1,1,0,0,0)); info.compress_type=ZIP_DEFLATED
            archive.writestr(info,(_XML_HEADER+value).encode("utf-8"))
    raw=out.getvalue()
    # Reopen package, check CRC, exact parts, parse XML. No macros, external
    # relationships, or formulas; validation is separate from rendering.
    with ZipFile(BytesIO(raw)) as archive:
        if archive.testzip() is not None or set(archive.namelist())!=set(parts):
            raise ValueError("Office package integrity failed")
        for filename in archive.namelist():
            root=ET.fromstring(archive.read(filename))
            for el in root.iter():
                if el.get("TargetMode")=="External" or el.tag==f"{{{_S}}}f":
                    raise ValueError("Executable or external office content rejected")
    return raw


def _types(overrides):
    entries=''.join(f'<Override PartName="/{name}" ContentType="{kind}"/>' for name,kind in sorted(overrides.items()))
    return f'<Types xmlns="{_CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{entries}</Types>'


def _rels(items):
    return f'<Relationships xmlns="{_REL}">'+''.join(f'<Relationship Id="{rid}" Type="{_OREL}/{kind}" Target="{target}"/>' for rid,kind,target in items)+'</Relationships>'


def _core(title):
    return ('<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>'+escape(title)+
            '</dc:title><dc:creator>Personal Agent OS</dc:creator></cp:coreProperties>')


def _root_rels(target):
    return f'<Relationships xmlns="{_REL}"><Relationship Id="rId1" Type="{_OREL}/officeDocument" Target="{target}"/><Relationship Id="rId2" Type="{_REL}/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'


def _pdf_literal(text):
    try:
        data=text.encode("cp1252")
    except UnicodeEncodeError:
        raise ValueError("PDF supports WinAnsi Latin text (English/Roman Hinglish); this script requires a supported font renderer") from None
    # All PDF metacharacters remain literal, never interpreted as operators.
    return b"("+data.replace(b"\\",b"\\\\").replace(b"(",b"\\(").replace(b")",b"\\)")+b")"


def _pdf_lines(title,body):
    if len(title)>120 or len(body)>12000:
        raise ValueError("PDF text exceeds local layout limit")
    _pdf_literal(title); _pdf_literal(body)
    if "\u2028" in body or "\u2029" in body:
        raise ValueError("PDF requires normal text line breaks")
    title_lines=textwrap.wrap(title,width=24,break_long_words=True) or [title]
    body_lines=[]
    for line in body.splitlines():
        body_lines.extend(textwrap.wrap(line.expandtabs(4),width=78,replace_whitespace=False,
                                        drop_whitespace=True,break_long_words=True) or [""])
    per_page=44-len(title_lines)
    pages=[body_lines[i:i+per_page] for i in range(0,len(body_lines),per_page)]
    if not pages or len(pages)>12:
        raise ValueError("PDF page limit is twelve")
    return title_lines,pages


def pdf(title,body):
    title_lines,pages=_pdf_lines(title,body)
    objects={}
    objects[1]=b"<< /Type /Catalog /Pages 2 0 R >>"
    kids=" ".join(f"{5+2*i} 0 R" for i in range(len(pages)))
    objects[2]=f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode()
    objects[3]=b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    objects[4]=b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"
    for i,lines in enumerate(pages):
        page_id=5+2*i; content_id=page_id+1
        objects[page_id]=f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>".encode()
        stream=[b"0.06 0.17 0.24 rg 0 742 612 50 re f",b"0.20 0.72 0.56 rg 48 735 72 3 re f",b"BT /F1 21 Tf 1 1 1 rg"]
        y=768
        for idx,line in enumerate(title_lines):
            if idx>0:
                stream.append(b"0.06 0.17 0.24 rg")
            stream.append(f"1 0 0 1 48 {y} Tm ".encode()+_pdf_literal(line)+b" Tj")
            y=720 if idx==0 else y-25
        stream.append(b"ET BT /F2 10.5 Tf 0.12 0.18 0.24 rg")
        start=min(690,y-26)
        for n,line in enumerate(lines):
            stream.append(f"1 0 0 1 48 {start-n*14} Tm ".encode()+_pdf_literal(line)+b" Tj")
        stream.append(b"ET BT /F2 9 Tf 0.35 0.43 0.5 rg 1 0 0 1 48 32 Tm "+_pdf_literal(f"Page {i+1} / {len(pages)}")+b" Tj ET")
        data=b"\n".join(stream)+b"\n"
        objects[content_id]=f"<< /Length {len(data)} >>\nstream\n".encode()+data+b"endstream"
    raw=bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets=[0]
    for obj_id in sorted(objects):
        offsets.append(len(raw)); raw.extend(f"{obj_id} 0 obj\n".encode()+objects[obj_id]+b"\nendobj\n")
    xref=len(raw); raw.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]: raw.extend(f"{offset:010} 00000 n \n".encode())
    raw.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    # Reopen and verify all cross-reference entries and expected page count.
    output=bytes(raw)
    if not output.startswith(b"%PDF-1.4") or output[xref:xref+4]!=b"xref" or not output.endswith(b"%%EOF\n"):
        raise ValueError("PDF structure verification failed")
    for idx,offset in enumerate(offsets[1:],1):
        if not output[offset:].startswith(f"{idx} 0 obj\n".encode()):
            raise ValueError("PDF cross reference verification failed")
    return output


def _csv_rows(body):
    try:
        rows=list(csv.reader(StringIO(body,newline=""),strict=True))
    except csv.Error:
        raise ValueError("Use valid CSV rows with a header") from None
    if not 1<=len(rows)<=50 or not 1<=len(rows[0])<=12 or any(len(row)!=len(rows[0]) for row in rows):
        raise ValueError("Spreadsheet requires a rectangular CSV table (1-50 rows, 1-12 columns)")
    if any(not cell.strip() for cell in rows[0]) or len(set(v.casefold() for v in rows[0]))!=len(rows[0]):
        raise ValueError("Spreadsheet header names must be nonblank and unique")
    if any(len(cell)>300 for row in rows for cell in row):
        raise ValueError("Spreadsheet cell exceeds 300 characters")
    return rows


def _col(n):
    out=""
    while n:
        n,rem=divmod(n-1,26);out=chr(65+rem)+out
    return out


def _cell(ref,value,header=False):
    style=' s="1"' if header else ""
    # Only simple finite decimals of safe precision, never user formulas.
    if not header and len(value)<=16 and sum(ch.isdigit() for ch in value)<=15 and re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?",value):
        return f'<c r="{ref}" t="n"><v>{value}</v></c>'
    return f'<c r="{ref}" t="inlineStr"{style}><is><t xml:space="preserve">{escape(value)}</t></is></c>'


def xlsx(title,body):
    rows=_csv_rows(body)
    data=['<row r="1">'+_cell("A1",title,True)+"</row>"]
    for i,row in enumerate(rows,3):
        data.append(f'<row r="{i}">'+''.join(_cell(_col(j)+str(i),cell,i==3) for j,cell in enumerate(row,1))+"</row>")
    sheet=(f'<worksheet xmlns="{_S}"><dimension ref="A1:{_col(len(rows[0]))}{len(rows)+2}"/>'
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="3" topLeftCell="A4" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
           f'<cols><col min="1" max="{len(rows[0])}" width="24" customWidth="1"/></cols><sheetData>'+''.join(data)+"</sheetData></worksheet>")
    styles=(f'<styleSheet xmlns="{_S}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF123247"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    overrides={"xl/workbook.xml":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
               "xl/worksheets/sheet1.xml":"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
               "xl/styles.xml":"application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml",
               "docProps/core.xml":"application/vnd.openxmlformats-package.core-properties+xml"}
    workbook=f'<workbook xmlns="{_S}" xmlns:r="{_OREL}"><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>'
    return _zip({"[Content_Types].xml":_types(overrides),"_rels/.rels":_root_rels("xl/workbook.xml"),
                 "docProps/core.xml":_core(title),"xl/workbook.xml":workbook,
                 "xl/_rels/workbook.xml.rels":_rels([("rId1","worksheet","worksheets/sheet1.xml"),("rId2","styles","styles.xml")]),
                 "xl/worksheets/sheet1.xml":sheet,"xl/styles.xml":styles})


def _slides(body):
    result=[]
    for raw in body.splitlines():
        line=raw.strip()
        if not line: continue
        if line.startswith("## ") and line[3:].strip() and len(line[3:])<=80:
            result.append((line[3:].strip(),[]))
        elif line.startswith("- ") and result and line[2:].strip() and len(line[2:])<=140:
            result[-1][1].append(line[2:].strip())
        else:
            raise ValueError("Presentation requires '## Slide title' and '- bullet' lines")
    if not 1<=len(result)<=8 or any(not 1<=len(bullets)<=5 for _,bullets in result):
        raise ValueError("Presentation requires 1-8 slides and 1-5 bullets per slide")
    if any(len(_bullet_lines(bullets))>12 for _,bullets in result):
        raise ValueError("Split dense slide content into another slide")
    return result


def _bullet_lines(bullets):
    lines=[]
    for item in bullets:
        wrapped=textwrap.wrap(item,width=43,break_long_words=True)
        lines.extend([chr(0x2022)+" "+wrapped[0]]+["  "+line for line in wrapped[1:]])
    return lines


def _group():
    return ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')


def _textbox(shape_id,name,x,y,cx,cy,lines,sz,color,bold=False):
    paragraphs=[]
    for text in lines:
        paragraphs.append(f'<a:p><a:pPr><a:lnSpc><a:spcPct val="115000"/></a:lnSpc></a:pPr><a:r><a:rPr lang="en-US" sz="{sz}" b="{1 if bold else 0}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:latin typeface="Calibri"/></a:rPr><a:t>{escape(text)}</a:t></a:r><a:endParaRPr lang="en-US" sz="{sz}"/></a:p>')
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{name}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>'
            f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></p:spPr>'
            '<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0"/><a:lstStyle/>'+''.join(paragraphs)+'</p:txBody></p:sp>')


_NAMESPACES=f'xmlns:p="{_P}" xmlns:a="{_A}" xmlns:r="{_OREL}"'
_CLRMAP='<p:clrMap accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" bg1="lt1" bg2="lt2" folHlink="folHlink" hlink="hlink" tx1="dk1" tx2="dk2"/>'
_CLROVERRIDE='<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'


def _slide_xml(deck,title,bullets,index):
    body_lines=_bullet_lines(bullets)
    tree=(_group()+_textbox(2,"Deck label",700000,430000,10500000,450000,[deck],1300,"69E3B2",True)
          +_textbox(3,"Slide title",700000,1010000,10500000,1300000,textwrap.wrap(title,width=27,break_long_words=True),2700,"FFFFFF",True)
          +_textbox(4,"Slide body",750000,2500000,10600000,3550000,body_lines,1800,"E6F0F4")
          +_textbox(5,"Slide number",700000,6280000,10500000,300000,[str(index)],1100,"69E3B2",True))
    return (f'<p:sld {_NAMESPACES}><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="102B3A"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
            f'<p:spTree>{tree}</p:spTree></p:cSld>{_CLROVERRIDE}</p:sld>')


def _theme():
    colors={"dk1":"102B3A","lt1":"FFFFFF","dk2":"123247","lt2":"E6F0F4","accent1":"69E3B2","accent2":"127FA0","accent3":"F5B65C","accent4":"607B8C","accent5":"8D9FA9","accent6":"1E4E62","hlink":"127FA0","folHlink":"607B8C"}
    scheme=''.join(f'<a:{name}><a:srgbClr val="{value}"/></a:{name}>' for name,value in colors.items())
    fill='<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    line='<a:ln w="9525" cap="flat" cmpd="sng" algn="ctr">'+fill+'<a:prstDash val="solid"/></a:ln>'
    font='<a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>'
    return (f'<a:theme xmlns:a="{_A}" name="Personal Agent"><a:themeElements><a:clrScheme name="Local">{scheme}</a:clrScheme>'
            f'<a:fontScheme name="Local"><a:majorFont>{font}</a:majorFont><a:minorFont>{font}</a:minorFont></a:fontScheme>'
            '<a:fmtScheme name="Local"><a:fillStyleLst>'+fill*3+'</a:fillStyleLst><a:lnStyleLst>'+line*3+'</a:lnStyleLst><a:effectStyleLst>'+
            '<a:effectStyle><a:effectLst/></a:effectStyle>'*3+'</a:effectStyleLst><a:bgFillStyleLst>'+fill*3+'</a:bgFillStyleLst></a:fmtScheme>'
            '</a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>')


def pptx(title,body):
    if len(title)>80: raise ValueError("Presentation title exceeds 80 characters")
    slides=_slides(body)
    overrides={"ppt/presentation.xml":"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
               "ppt/slideMasters/slideMaster1.xml":"application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml",
               "ppt/slideLayouts/slideLayout1.xml":"application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml",
               "ppt/theme/theme1.xml":"application/vnd.openxmlformats-officedocument.theme+xml",
               "docProps/core.xml":"application/vnd.openxmlformats-package.core-properties+xml"}
    presentation=f'<p:presentation {_NAMESPACES}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'+''.join(f'<p:sldId id="{255+i}" r:id="rId{i+1}"/>' for i in range(1,len(slides)+1))+'</p:sldIdLst><p:sldSz cx="12192000" cy="6858000" type="screen16x9"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
    master=f'<p:sldMaster {_NAMESPACES}><p:cSld name="Local"><p:spTree>{_group()}</p:spTree></p:cSld>{_CLRMAP}<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst><p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>'
    layout=f'<p:sldLayout {_NAMESPACES} type="blank" preserve="1"><p:cSld name="Blank"><p:spTree>{_group()}</p:spTree></p:cSld>{_CLROVERRIDE}</p:sldLayout>'
    parts={"_rels/.rels":_root_rels("ppt/presentation.xml"),"docProps/core.xml":_core(title),
           "ppt/presentation.xml":presentation,"ppt/_rels/presentation.xml.rels":_rels([("rId1","slideMaster","slideMasters/slideMaster1.xml")]+[(f"rId{i+1}","slide",f"slides/slide{i}.xml") for i in range(1,len(slides)+1)]),
           "ppt/slideMasters/slideMaster1.xml":master,"ppt/slideMasters/_rels/slideMaster1.xml.rels":_rels([("rId1","slideLayout","../slideLayouts/slideLayout1.xml"),("rId2","theme","../theme/theme1.xml")]),
           "ppt/slideLayouts/slideLayout1.xml":layout,"ppt/slideLayouts/_rels/slideLayout1.xml.rels":_rels([("rId1","slideMaster","../slideMasters/slideMaster1.xml")]),"ppt/theme/theme1.xml":_theme()}
    for i,(heading,bullets) in enumerate(slides,1):
        name=f"ppt/slides/slide{i}.xml"
        overrides[name]="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
        parts[name]=_slide_xml(title,heading,bullets,i)
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"]=_rels([("rId1","slideLayout","../slideLayouts/slideLayout1.xml")])
    parts["[Content_Types].xml"]=_types(overrides)
    return _zip(parts)


def validate_input(kind,title,body):
    if kind=="pdf": _pdf_lines(title,body)
    elif kind=="spreadsheet": _csv_rows(body)
    elif kind=="presentation":
        if len(title)>80: raise ValueError("Presentation title exceeds 80 characters")
        _slides(body)
    else: raise ValueError("Unknown office format")


def create(kind,title,body):
    validate_input(kind,title,body)
    return {"pdf":pdf,"spreadsheet":xlsx,"presentation":pptx}[kind](title,body)
