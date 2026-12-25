import math, struct

LOC=struct.Struct('<12I8f')
SIZES={1:112,9:112,3:48}


def parse_tso(data):
    if len(data)<16:raise ValueError('Truncated TSO header')
    version,n,m,serial,g=struct.unpack_from('<5H',data)
    if version!=203 or data[10:16]!=b'\xaa'*6:raise ValueError('Expected PC TSO v203')
    start=16+48*n
    end=start+LOC.size*m
    if end>len(data):raise ValueError('Truncated TSO tables')
    items=list(LOC.iter_unpack(data[start:end]))
    if len({r[1] for r in items})!=m:raise ValueError('Duplicate locator ID')
    triggers=[]
    pos=end
    for i in range(g):
        if pos+12>len(data):raise ValueError('Truncated trigger header')
        kind,count,key=struct.unpack_from('<3I',data,pos)
        if kind not in SIZES or count>1:raise ValueError('Unknown trigger layout')
        size=SIZES[kind]+16*count
        if pos+size>len(data):raise ValueError('Truncated trigger')
        triggers.append(dict(offset=pos,kind=kind,key=key,center=struct.unpack_from('<3f',data,pos+16),
                             extra=data[pos+SIZES[kind]:pos+size].hex()))
        pos+=size
    if pos!=len(data):raise ValueError('Unaccounted TSO bytes')
    if not all(math.isfinite(x) for r in items for x in r[12:]):raise ValueError('Invalid transform')
    return dict(n=n,serial=serial,start=start,items=items,triggers=triggers)



def rebuild(source, edits, additions, fresh=False, move_line=None, lines=(),line_sources=None,object_sources=None):
    """edits maps source indices to (group, xyz, optional xyzw).
    additions contains (template index, new id, group, xyz, xyzw).
    """
    parsed=parse_tso(source)
    rows=parsed['items']
    start=parsed['start']
    linked={t['key'] for t in parsed['triggers']}
    if fresh:
        if edits:raise ValueError('New TSO cannot contain original placements')
        out=bytearray(struct.pack('<5H',203,0,0,parsed['serial'],0)+b'\xaa'*6)
        if lines:out=bytearray(source[:start])
        tail=bytearray()
    else:
        if set(edits)!=set(range(len(rows))):
            raise ValueError('Original markers missing. Restore them or start a new TSO.')
        end=start+80*len(rows)
        out=bytearray(source[:end])
        tail=bytearray(source[end:])
    def transform(offset,group,xyz,rotation):
        struct.pack_into('<I',out,offset,group)
        struct.pack_into('<3f',out,offset+48,*xyz)
        if rotation is not None:struct.pack_into('<4f',out,offset+64,*rotation)
    for i,(group,xyz,rotation) in edits.items():
        row=rows[i]
        offset=start+80*i
        if group==row[0] and tuple(xyz)==row[12:15] and rotation is None:continue
        if row[1] in linked:
            if not move_line or group!=row[0]:
                raise ValueError(f'Locator {row[1]:08X} has a linked trigger. Leave its group unchanged.')
            for trigger in parsed['triggers']:
                if trigger['key']==row[1]:
                    move_line(row,xyz,rotation,trigger,tail,trigger['offset']-end)
        transform(offset,group,xyz,rotation)
    count=len(edits)+len(additions)+len(lines)
    if count>65535:raise ValueError('Too many placements for PC TSO')
    for i,key,group,xyz,rotation in additions:
        external=(object_sources or {}).get(key)
        if key in linked:raise ValueError('Linked ID')
        offset=len(out)
        if external is not None:
            if len(external)!=LOC.size:raise ValueError('Invalid library placement')
            out.extend(external)
        else:
            if not 0<=i<len(rows) or rows[i][1] in linked:
                raise ValueError('Invalid template or linked ID')
            out.extend(source[start+80*i:start+80*(i+1)])
        struct.pack_into('<I',out,offset+4,key)
        transform(offset,group,xyz,rotation)
    triggers=0 if fresh else len(parsed['triggers'])
    for i,key,group,xyz,rotation in lines:
        line_data,line_table=source,parsed
        if line_sources and key in line_sources:
            line_data,i=line_sources[key]
            line_table=parse_tso(line_data)
        row=line_table['items'][i]
        matches=[t for t in line_table['triggers'] if t['key']==row[1]]
        if len(matches)!=1 or group!=row[0] or not move_line:
            raise ValueError('Expected one linked trigger in the original group')
        if key in linked and not (fresh and key==row[1]):
            raise ValueError('Mission line ID already in use')
        t=matches[0]
        at=t['offset']
        offset=len(out)
        pos=line_table['start']+80*i
        out.extend(line_data[pos:pos+80])
        struct.pack_into('<I',out,offset+4,key)
        transform(offset,group,xyz,rotation)
        k=len(tail)
        tail.extend(line_data[at:at+SIZES[t['kind']]+len(bytes.fromhex(t['extra']))])
        struct.pack_into('<I',tail,k+8,key)
        move_line(row,xyz,rotation,t,tail,k)
        triggers+=1
    if triggers>65535:raise ValueError('Too many triggers')
    struct.pack_into('<H',out,8,triggers)
    struct.pack_into('<H',out,4,count)
    out.extend(tail)
    parse_tso(out)
    return bytes(out)
