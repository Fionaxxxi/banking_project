"""Region union and conservative two-column reading order."""


def merge_regions(boxes):
    result=[]
    for box in boxes:
        merged=list(box);changed=True
        while changed:
            changed=False
            for existing in list(result):
                if not (merged[2]<existing[0] or merged[0]>existing[2] or merged[3]<existing[1] or merged[1]>existing[3]):
                    merged=[min(merged[0],existing[0]),min(merged[1],existing[1]),max(merged[2],existing[2]),max(merged[3],existing[3])]
                    result.remove(existing);changed=True
        result.append(tuple(merged))
    return result


def reading_order(blocks):
    def box(b):return b.metadata.get('reading_bbox') or b.metadata.get('source_regions',[{}])[0].get('bbox',(0,0,1,1))
    narrow=[b for b in blocks if box(b)[2]-box(b)[0]<.47 and b.block_type!='table' and not (box(b)[1]>.88 and b.metadata.get('font_size_pt',11)<=8)]
    left=[b for b in narrow if box(b)[2]<=.51]
    right=[b for b in narrow if box(b)[0]>=.49]
    if len(left)>=2 and len(right)>=2:
        top=max(min(box(b)[1] for b in left),min(box(b)[1] for b in right))
        bottom=min(max(box(b)[3] for b in left),max(box(b)[3] for b in right))
        # Only a clear vertical overlap with a genuine gutter triggers columns.
        gutter=min(box(b)[0] for b in right)-max(box(b)[2] for b in left)
        if bottom>top and gutter>.025:
            columns={id(b) for b in left+right}
            before=[b for b in blocks if id(b) not in columns and box(b)[3]<=top]
            after=[b for b in blocks if id(b) not in columns and b not in before]
            return sorted(before,key=lambda b:(box(b)[1],box(b)[0]))+sorted(left,key=lambda b:box(b)[1])+sorted(right,key=lambda b:box(b)[1])+sorted(after,key=lambda b:(box(b)[1],box(b)[0]))
    return sorted(blocks,key=lambda b:(box(b)[1],box(b)[0]))
