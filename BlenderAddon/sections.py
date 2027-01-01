ICONS={'route':'CURVE_DATA','surfaces':'MATERIAL','collision':'MOD_PHYSICS',
       'grid':'GRID','race':'OBJECT_DATA','environment':'WORLD','lights':'LIGHT',
       'custom_motion':'ACTION','clips':'ACTION','particles':'PARTICLES','weather':'LIGHT_SUN','flags':'BOOKMARKS','map_export':'EXPORT'}

def section(layout,key,title,closed=True,icon=None):
    header,body=layout.panel('GASSAR_'+key,default_closed=closed)
    header.label(text=title,icon=icon or ICONS.get(key,'NONE'))
    return body
