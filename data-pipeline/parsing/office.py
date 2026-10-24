"""OpenXML bounds and native merged-cell provenance for the M2 adapter."""
import re
from zipfile import ZipFile


def preflight(path,max_cells):
    if path.suffix.lower() not in {'.xlsx','.docx','.pptx'}:return
    with ZipFile(path) as archive:
        if sum(i.file_size for i in archive.infolist())>128*1024*1024:raise ValueError('parse_expansion_budget_exceeded')
        if path.suffix.lower()=='.xlsx':
            from openpyxl.utils.cell import range_boundaries
            count=0
            for name in archive.namelist():
                if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml',name):continue
                with archive.open(name) as stream:prefix=stream.read(4096).decode('utf-8',errors='replace')
                match=re.search(r'<dimension\b[^>]*\bref="([A-Z0-9:]+)"',prefix)
                if match:
                    _,_,column,row=range_boundaries(match[1]);count+=column*row
            if count>max_cells:raise ValueError('parse_cell_budget_exceeded')


def merged_spans(document,path):
    tables=[b for b in document.content_blocks if b.block_type=='table']
    if path.suffix.lower()=='.docx':
        from docx import Document
        from models.document import CellIR
        source=Document(path)
        for ti,(block,table) in enumerate(zip(tables,source.tables)):
            anchors={};coordinates={}
            for ri,row in enumerate(table.rows):
                for ci,cell in enumerate(row.cells):
                    # The same XML element repeats over the occupied grid slots.
                    key=cell._tc
                    anchors.setdefault(key,(ri,ci));coordinates.setdefault(key,[]).append((ri,ci))
            block.cells=[]
            for element,(ri,ci) in anchors.items():
                occupied=coordinates[element]
                rs=max(r for r,c in occupied)-ri+1;cs=max(c for r,c in occupied)-ci+1
                matrix=([block.headers] if block.headers else [])+block.rows
                block.cells.append(CellIR(cell_id=f'docx:{ti}:{ri}:{ci}',row_index=ri,column_index=ci,raw_value=matrix[ri][ci],
                    source_ref=f'docx:table:{ti}:row:{ri}:column:{ci}',metadata={'span':(rs,cs)}))
    elif path.suffix.lower()=='.xlsx':
        import xml.etree.ElementTree as ET
        from openpyxl.utils.cell import range_boundaries
        # Merge definitions are small XML metadata; do not instantiate a second
        # fully materialized workbook simply to recover spans.
        with ZipFile(path) as archive:
            import posixpath
            book=ET.fromstring(archive.read('xl/workbook.xml'))
            rels=ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
            targets={r.attrib['Id']:r.attrib['Target'] for r in rels}
            sheets={}
            for sheet in book.findall('.//{*}sheet'):
                rid=sheet.attrib.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                target=targets.get(rid,'')
                name=target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
                if name.startswith('xl/worksheets/') and name in archive.namelist():sheets[sheet.attrib['name']]=name
            for block in tables:
                sheet=sheets.get(block.metadata.get('sheet_name'))
                if not sheet:continue
                root=ET.fromstring(archive.read(sheet))
                by_address={c.cell_range.rsplit('!',1)[-1]:c for c in block.cells}
                header=block.metadata.get('header_cell_range','')
                for merge in root.findall('.//{*}mergeCell'):
                    c0,r0,c1,r1=range_boundaries(merge.attrib['ref'])
                    from openpyxl.utils import get_column_letter
                    address=f'{get_column_letter(c0)}{r0}'
                    cell=by_address.get(address)
                    if cell:
                        cell.metadata['span']=(r1-r0+1,c1-c0+1)
                    elif header and re.search(r'![A-Z]+'+str(r0)+r':',header):
                        block.metadata.setdefault('header_spans',{})[str(c0-1)]=(r1-r0+1,c1-c0+1)
