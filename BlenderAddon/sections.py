def section(layout,key,title,closed=True):
    header,body=layout.panel('GASSAR_'+key,default_closed=closed)
    header.label(text=title)
    return body
