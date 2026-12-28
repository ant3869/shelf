"""Shelf • local visual catalogue for Python 3.10+ with Tk and Pillow 10+."""
import os
import sys
import io
import json
import queue
import re
import sqlite3
import subprocess
import threading
import time
import warnings
import zipfile
from pathlib import Path
from collections import Counter
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageOps, ImageTk, ImageGrab
except ImportError:
    if __name__ == '__main__':
        tk.Tk().withdraw()
        messagebox.showerror('Shelf needs Pillow', 'Install the image library with this command in PowerShell, then reopen Shelf.\n\npy -m pip install Pillow')
        sys.exit(1)
    raise

APP = Path(os.environ.get('LOCALAPPDATA') or (Path.home()/'.local/share')) / 'ShelfVisual'
SKIP = set('node_modules __pycache__ venv env site-packages target vendor obj dist build packages bower_components windows programdata appdata recovery system32 $recycle.bin'.split()) | {'system volume information', 'program files', 'program files (x86)'}
NOISE = {'thumbs.db','desktop.ini','package-lock.json','yarn.lock','pnpm-lock.yaml','cargo.lock','poetry.lock','license','license.md','license.txt','changelog.md','contributing.md'}
IMG = set('jpeg jpg webp png bmp gif tif tiff'.split())
CODE = set('py pyw js jsx ts tsx css php html htm cs sln csproj go rs c cpp h hpp java ipynb sh ps1 ino swift lua gd rb kt java vue yaml yml toml json md txt rst'.split())
KIT = set('blend obj stl 3mf step stp scad fbx wav aif aiff mp3 ogg mp4 mov mkv avi webm m4a flac psd ai eps svg otf ttf pdf doc docx xls xlsx ppt pptx epub glb gltf wmv mpeg rtf kra xcf csv 7z rar tar gz iso exe msi msix bat cmd msi dmg apk'.split())
ZIP = {'zip','cbz','jar'}
PACKED = {'3mf','docx','pptx','xlsx','odt','odp','ods','kra','epub'}
ALLOWED = CODE | IMG | KIT | ZIP | PACKED
MARK = set('package.json pyproject.toml setup.py cargo.toml project.godot go.mod pom.xml cmakelists.txt platformio.ini manifest.json'.split())
MAXPIC = 18 * 1024 * 1024
MAXZIP = 512 * 1024 * 1024
PIC_SIZE = (760,410)
FORMAT = ('PNG','JPEG','BMP','GIF','WEBP','TIFF')
MUTE = '#a7b1c2'
INK = '#f1f5fb'
BG = '#101215'
SIDE = '#181b20'
LINE = '#2b3038'
BLUE = '#0867de'
FACE = 'Segoe UI' if os.name=='nt' else 'Open Sans'

def key(p):
    return os.path.normcase(os.path.abspath(p))

def ext(n):
    return n.lower().rsplit('.',1)[-1] if '.' in n else ''

def simple(s):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', ' ', str(s)).split())

def pretty(s):
    s = re.sub(r'[-_](?:main|master)$', '', s.strip(), flags=re.I)
    return simple(re.sub(r'[_-]+',' ',s)) or 'Untitled'

def safe_item(p):
    if p.name.startswith(('.', '~$')) or (p.name.lower() in SKIP or p.name.lower() in NOISE):
        return False
    try:
        info = p.lstat()
        return not (getattr(info,'st_file_attributes',0) & (0x400 | 0x1000 | 0x40000 | 0x400000) or p.is_symlink())
    except OSError:
        return False

def prio(n):
    norm=n.lower().replace('\\','/')
    base=norm.rsplit('/',1)[-1]
    if re.fullmatch(r'readme(?:\.(md|markdown|rst|txt))?', base): rank=0
    elif base in MARK or base.endswith(('.sln','.ino','.csproj')): rank=1
    elif ext(base) in IMG:
        rank = 8 if re.search(r'favicon|badge|icon|logo|avatar|sprite|button', base) else (2 if re.search(r'screen.?shot|preview|cover|before.?after|demo|example|render|sample|hero',norm) else 3)
    elif ext(base) in KIT|ZIP: rank=4
    else: rank=6
    return rank,norm.count('/'),len(norm),norm

def readme_info(buf):
    title, lines = '', []
    fence=False
    for original in buf.decode('utf-8-sig', errors='replace').splitlines()[:120]:
        line=original.strip()
        if line.startswith(('~~~',chr(96)*3)):
            fence=not fence
            continue
        if fence or not line or line.startswith(('!','[!','<!--','<img','<a ','|','>','---','===','http','::')): continue
        line=re.sub(r'<[^>]*>|!\[[^]]*\]\([^)]*\)',' ',line)
        line=re.sub(r'\[([^]]*)\]\([^)]*\)',r'\1',line).replace(chr(96),'').replace('**','')
        line=simple(line)
        if not line: continue
        if line.startswith('#'):
            if not title and line.startswith('# ') and len(line)<110:title=line[2:].strip()
            if lines:break
        elif not line.startswith(('- ','* ','$ ','npm ','pip ')) and (len(line)>17 or lines):
            lines.append(line)
            if len(' '.join(lines))>120 or line.endswith(('.', '!', '?')):break
    return title,simple(' '.join(lines))[:275]

def read_image(raw):
    if not raw or len(raw)>MAXPIC:return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw),formats=FORMAT) as im:
                if im.width*im.height>28_000_000 or min(im.size)<20: return None
                im.draft('RGB',PIC_SIZE)
                im.thumbnail((1080,760))
                im=ImageOps.exif_transpose(im)
                if 'A' in im.getbands() or 'transparency' in im.info:
                    top=im.convert('RGBA')
                    bg=Image.new('RGB',top.size,'#e3e8ed')
                    bg.paste(top,mask=top.getchannel('A'))
                    return bg
                return im.convert('RGB')
    except Exception:
        return None

def paste_image(parent):
    try:
        img=ImageGrab.grabclipboard()
        if isinstance(img,Image.Image) and img.width*img.height<=28_000_000 and min(img.size)>15:
            return sheet([img.convert('RGB')])
    except (OSError,ValueError,NotImplementedError,ImportError,Image.DecompressionBombError):
        pass
    messagebox.showinfo('Paste a screenshot','Copy an image first. In Windows, press Win + Shift + S to capture the part of an app or web page that shows what it does.',parent=parent)
    return None

def sheet(pictures):
    if not pictures:return None
    w,h=PIC_SIZE
    result=Image.new('RGB',(w,h),'#15191e')
    if len(pictures)==1:
        img=pictures[0]
        if .86<= img.width/img.height <= 2.65:
            result=ImageOps.fit(img,(w,h),method=Image.Resampling.LANCZOS,centering=(.5,.34))
        else:
            img=ImageOps.contain(img,(w,h))
            result.paste(img,((w-img.width)//2,(h-img.height)//2))
    else:
        slots=[(0,0,w//2-2,h),(w//2+2,0,w//2-2,h)]
        if len(pictures)==3:slots[1:]=[(w//2+2,0,w//2-2,h//2-2),(w//2+2,h//2+2,w//2-2,h//2-2)]
        if len(pictures)>=4:slots=[(x,y,w//2-2,h//2-2) for y in (0,h//2+2) for x in (0,w//2+2)]
        for img,(x,y,iw,ih) in zip(pictures,slots):
            result.paste(ImageOps.fit(img,(iw,ih),method=Image.Resampling.LANCZOS),(x,y))
    out=io.BytesIO()
    result.save(out,'JPEG',quality=86)
    return out.getvalue()

def limited(p,limit):
    if p.is_file() and p.stat().st_size<=limit and safe_item(p):
        with p.open('rb') as src:return src.read(limit)
    return b''

def evidence(names,get):
    title,description='',''
    pics=[]
    tries=0
    for n in names:
        rank=prio(n)[0]
        try:
            if rank==0 and not (title or description):
                title,description=readme_info(get(n,80*1024)[:24000])
            if ext(n) in IMG and len(pics)<4 and tries<12:
                tries+=1
                image=read_image(get(n,MAXPIC))
                if image:
                    pics.append(image)
                    if rank==2 or len(pics)>=4:break
        except Exception:
            continue
    return title,description,sheet(pics)

def zip_evidence(path,preview_only=False):
    size=path.stat().st_size
    if size>MAXZIP:raise ValueError('Large archive')
    with path.open('rb') as f:
        f.seek(max(0,size-65557))
        trailer=f.read()
    off=trailer.rfind(b'PK\x05\x06')
    if off<0 or len(trailer)-off<22 or int.from_bytes(trailer[off+10:off+12],'little')>30000 or int.from_bytes(trailer[off+12:off+16],'little')>12*1024*1024:raise ValueError()
    with zipfile.ZipFile(path,'r') as z:
        members={}
        for zi in z.infolist():
            n=zi.filename.replace('\\','/')
            parts=n.split('/')
            if zi.is_dir() or len(n)>600 or any(not part or part.startswith('.') or part.lower() in SKIP for part in parts):continue
            if parts[-1].lower() in NOISE:continue
            members[n]=zi
        if preview_only:
            pictures=[n for n in members if ext(n) in IMG and re.search(r'thumbnail|preview|cover|mergedimage|plate_\d+',n,re.I)]
            names=sorted(pictures,key=lambda n:(not bool(re.search(r'thumbnail|preview|cover',n,re.I)),prio(n)))[:1]
        else:
            names=sorted(members,key=prio)
        def get(n,limit):
            it=members[n]
            if it.flag_bits&1 or it.compress_type not in (0,8) or it.file_size>limit or it.compress_size>MAXPIC:return b''
            with z.open(it) as src:return src.read(limit)
        return names,evidence(names,get)

def card(root,files=None):
    isdir=files is not None
    heading,summary,cover='','',None
    kind='Folder' if isdir else ext(root.name).upper() or 'File'
    if isdir:
        paths={p.relative_to(root).as_posix():p for p in files}
        names=sorted(paths,key=prio)
        heading,summary,cover=evidence(names,lambda n,lim: limited(paths[n],lim))
        if any(prio(n)[0]==1 for n in names) or (heading and any(ext(n) in CODE-{'md','txt','rst'} for n in names)): kind='Project'
    else:
        names=[root.name]
        if ext(root.name) in ZIP:
            try:names,(heading,summary,cover)=zip_evidence(root)
            except Exception:summary='Preview unavailable. This archive may be too large, encrypted or unreadable.'
        elif ext(root.name) in PACKED:
            try:cover=zip_evidence(root,True)[1][2]
            except (OSError,ValueError,zipfile.BadZipFile,KeyError,NotImplementedError,RuntimeError):pass
        elif ext(root.name) in IMG:
            preview=read_image(limited(root,MAXPIC))
            if preview:cover=sheet([preview])
        elif prio(root.name)[0]==0:heading,summary=readme_info(limited(root,80000))
    title=heading or pretty(root.name if isdir else root.stem)
    types=Counter(ext(n) for n in names if ext(n) and len(ext(n))<=6)
    return (key(root),str(root),kind,title,summary,cover,json.dumps(names[:80]),len(names),json.dumps(types.most_common(6)))

def scan(root,emit,stop):
    counters=Counter()
    def send(p,files=None):
        try:
            emit('item',card(p,files))
            counters['items']+=1
        except Exception:counters['errors']+=1
    def walk(p,depth,group=None):
        if stop.is_set() or depth>26:return
        if counters['dirs']>=10000 or counters['files']>=80000:
            counters['limited']=1
            return
        counters['dirs']+=1
        if counters['dirs']%60==0:emit('status',counters['dirs'])
        dirs=[];items=[];project=False
        try:
            for child in p.iterdir():
                if stop.is_set():return
                name=child.name.lower()
                if name=='.git':project=True
                if not safe_item(child):continue
                if child.is_dir():dirs.append(child)
                elif child.is_file():
                    if name in MARK or name.endswith(('.sln','.csproj','.ino')):project=True
                    if ext(name) in ALLOWED or prio(name)[0]==0:
                        items.append(child)
                        counters['files']+=1
                        if counters['files']>=80000:counters['limited']=1;break
        except OSError:
            counters['errors']+=1
            return
        dirs.sort(key=lambda d:d.name.casefold())
        items.sort(key=lambda d:d.name.casefold())
        if any(prio(f.name)[0]==0 for f in items) and (any(ext(f.name) in CODE-{'md','txt','rst','json'} for f in items) or any(d.name.lower() in {'doc','docs','src','images','screenshots','assets','examples','preview'} for d in dirs)):
            project=True
        if p.name.lower() in {'downloads','desktop','documents','pictures'} or p.parent==p:project=False
        owner=group is None and project
        if owner:group=[]
        if group is not None:group.extend(items)
        elif items:
            separate=ZIP | {'msi','exe','msix','apk','7z','rar','iso','dmg','gz','tar'}
            if depth==0:
                separate=separate | PACKED | {'pdf','doc','ipynb','blend','psd','mp4','mkv','mov','avi','webm','py','pyw','ps1','html'}
            groupable=[x for x in items if ext(x.name) not in separate]
            singles=[x for x in items if ext(x.name) in separate]
            if depth==0 and len(groupable)<=2 and not any(ext(x.name) in IMG for x in groupable):
                singles=items
            elif groupable:
                send(p,groupable)
            for child in singles:
                if stop.is_set():return
                send(child)
        for child in dirs:
            if stop.is_set() or counters['limited']:break
            walk(child,depth+1,group)
        if owner and group and not stop.is_set():send(p,group)
    if root.is_dir():
        if safe_item(root) or root.parent==root:walk(root,0)
        else:counters['errors']+=1
    elif root.is_file() and safe_item(root):send(root)
    else:counters['errors']+=1
    return counters

def database(folder=APP):
    folder.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(folder/'library.sqlite3',timeout=4)
    db.row_factory=sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS cards(
      id TEXT PRIMARY KEY, path TEXT, kind TEXT, label TEXT, summary TEXT, art BLOB,
      names TEXT, amount INTEGER, counts TEXT, custom TEXT DEFAULT '',
      memo TEXT DEFAULT '', section TEXT DEFAULT '', chosen BLOB,
      saved INTEGER DEFAULT 0, links TEXT DEFAULT '[]')""")
    return db

def insert(db,row):
    db.execute("""INSERT INTO cards(id,path,kind,label,summary,art,names,amount,counts)
    VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET path=excluded.path,
    kind=excluded.kind,label=excluded.label,summary=excluded.summary,art=excluded.art,
    names=excluded.names,amount=excluded.amount,counts=excluded.counts""",row)

def title(row):
    return simple(row['custom'] or row['label'])

def label(box,text,size=14,color=INK,bold=False,**kwargs):
    return tk.Label(box,text=text,fg=color,bg=box.cget('bg'),font=(FACE,-size,'bold' if bold else 'normal'),anchor='w',justify='left',borderwidth=0,**kwargs)

def button(box,text,cmd,style='',pad=8):
    color={'main':BLUE,'nav':'#104583','soft':LINE,'quiet':box.cget('bg')}.get(style,'#262c35')
    b=tk.Button(box,text=text,command=cmd,fg=INK,bg=color,activebackground='#1558aa',activeforeground='white',
                bd=0,relief='flat',overrelief='flat',highlightthickness=0,highlightbackground=color,
                cursor='hand2',padx=12,pady=pad,font=(FACE,-14,'bold' if style=='main' else 'normal'))
    b.bind('<Enter>',lambda e:b.config(bg='#0a78f5' if style=='main' else '#384355'))
    b.bind('<Leave>',lambda e:b.config(bg=color))
    return b

def crop(text,n):
    text=simple(text)
    return text if len(text)<=n else text[:max(1,n-1)].rstrip()+'…'

def path_end(text,n=42):
    return text if len(text)<=n else '…'+text[-(n-1):]

def reveal(p):
    f=Path(p)
    if not f.exists():return messagebox.showwarning('Item unavailable','Check that the drive is connected and the item is still there.\n\n'+str(f))
    folder=f if f.is_dir() else f.parent
    if os.name=='nt':os.startfile(str(folder))
    else:subprocess.Popen(['open' if sys.platform=='darwin' else 'xdg-open',str(folder)])

def draw(box,r,w,h):
    c=tk.Canvas(box,width=w,height=h,bd=0,bg='#192131',highlightthickness=0)
    raw=r['chosen'] or r['art']
    if raw:
        try:
            with Image.open(io.BytesIO(raw)) as pic:
                c.art=ImageTk.PhotoImage(ImageOps.fit(pic,(w,h),method=Image.Resampling.LANCZOS))
            c.create_image(0,0,image=c.art,anchor='nw')
            return c
        except Exception:pass
    palettes=[('#15273b','#60bbff'),('#25243e','#b7acff'),('#12302d','#71dfc6'),('#302622','#ffbf78')]
    base,accent=palettes[sum(map(ord,r['kind']))%len(palettes)]
    c.config(bg=base)
    info=json.loads(r['counts'])[:5]
    c.create_text(14,12,anchor='nw',text=r['kind'].upper()+'    /    '+str(r['amount'])+(' FILES' if r['amount']!=1 else ' FILE'),fill=accent,font=(FACE,-12,'bold'))
    blurb=r['memo'] or r['summary']
    names=json.loads(r['names'])
    if not blurb:blurb='  ·  '.join(Path(n).name for n in names[:4]) or title(r)
    c.create_text(14,37,text=crop(blurb,max(22,int((w-30)/8.5)*max(1,(h-72)//21))),width=w-28,anchor='nw',font=(FACE,-15),fill=INK)
    if info:
        total=sum(b for _,b in info);x=14
        for i,(a,b) in enumerate(info):
            end=x+int((w-28)*b/total)
            c.create_rectangle(x,h-12,end-2,h-8,fill=palettes[(i+sum(map(ord,r['kind'])))%4][1],outline='')
            x=end
        if h>=125:c.create_text(14,h-23,anchor='sw',text=crop('    '.join(str(n)+' '+t.upper() for t,n in info),max(18,(w-26)//8)),fill=accent,font=(FACE,-11))
    return c

def clean_box(box):
    for w in box.winfo_children():w.destroy()

class Shelf:
    def __init__(self,root,db):
        self.root=root;self.db=db
        self.flt='Library';self.current=None;self.page=0;self.per=6
        self.cancel=threading.Event();self.q=queue.Queue(16);self.busy=False
        self.drawtimer=None;self.cards={};self.num=0
        root.title('Shelf   •   Visual library')
        root.config(bg=BG);root.minsize(940,610)
        root.geometry('%dx%d'%(min(1390,root.winfo_screenwidth()-68),min(895,root.winfo_screenheight()-105)))
        self.side=tk.Frame(root,bg=SIDE,width=190)
        self.side.pack(side='left',fill='y');self.side.pack_propagate(False)
        brand=tk.Frame(self.side,bg=SIDE);brand.pack(fill='x',padx=15,pady=(22,26))
        mark=tk.Canvas(brand,bg=SIDE,width=32,height=32,highlightthickness=0)
        mark.pack(side='left',padx=(0,8))
        for x,y in [(0,6),(9,1),(18,5)]:
            mark.create_polygon(x,y,x+7,y,x+7+(5 if x>12 else 0),30,x+(5 if x>12 else 0),30,fill='#1884ff')
            mark.create_rectangle(x+2+(4 if x>12 else 0),25,x+5+(4 if x>12 else 0),27,fill=SIDE,outline='')
        label(brand,'Shelf',28,bold=True).pack(side='left')
        self.cancel_btn=button(self.side,'Stop scan',self.cancel.set)
        self.foot=label(self.side,'On this PC',12,MUTE,wraplength=158)
        self.foot.pack(side='bottom',fill='x',padx=16,pady=(8,17))
        self.nav=tk.Frame(self.side,bg=SIDE);self.nav.pack(fill='both',expand=True,padx=10)
        self.detail=tk.Frame(root,width=324,bg=SIDE)
        self.detail.pack(side='right',fill='y');self.detail.pack_propagate(False)
        self.center=tk.Frame(root,bg=BG)
        self.center.pack(fill='both',expand=True,padx=18,pady=(17,10))
        top=tk.Frame(self.center,bg=BG);top.pack(fill='x',pady=(2,16))
        self.add=button(top,'+  Add folder',self.pick,'main')
        self.add.pack(side='right',padx=(7,1))
        self.single=button(top,'Add files',self.pick_files)
        self.single.pack(side='right')
        self.head=label(top,'My library',24,bold=True);self.head.pack(side='left',fill='x',expand=True)
        foot=tk.Frame(self.center,bg=BG);foot.pack(side='bottom',fill='x',pady=(8,0))
        self.prev=button(foot,'‹   Back',lambda:self.turn(-1),'quiet',4)
        self.prev.pack(side='left')
        self.nxt=button(foot,'Next   ›',lambda:self.turn(1),'quiet',4)
        self.nxt.pack(side='right')
        self.pageinfo=label(foot,'',12,MUTE);self.pageinfo.configure(anchor='center')
        self.pageinfo.pack(expand=True,fill='both')
        self.grid=tk.Frame(self.center,bg=BG);self.grid.pack(expand=True,fill='both')
        self.grid.bind('<Configure>',self.resize)
        root.bind('<Control-v>',self.paste);root.bind('<Prior>',lambda e:self.turn(-1));root.bind('<Next>',lambda e:self.turn(1))
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.update_idletasks()
        self.render()

    def resize(self,event):
        if self.drawtimer:self.root.after_cancel(self.drawtimer)
        self.drawtimer=self.root.after(140,self.render)

    def turn(self,d):
        new=self.page+d
        if 0<=new and new*self.per<self.num:
            self.page=new;self.current=None;self.render()

    def change(self,f):
        self.flt=f;self.page=0;self.current=None;self.render()

    def render(self):
        self.drawtimer=None
        clean_box(self.nav);clean_box(self.grid);self.cards.clear()
        n,inbox,saved=self.db.execute("SELECT count(*),sum(section=''),sum(saved) FROM cards").fetchone()
        sections=[r[0] for r in self.db.execute("SELECT distinct section FROM cards WHERE section<>'' ORDER BY section COLLATE NOCASE")]
        self.sections=list(dict.fromkeys(['Tools to try','In progress','Asset packs','Reference']+sections))
        if isinstance(self.flt,tuple) and self.flt[0] not in self.sections:self.flt='Library'
        def navbtn(box,txt,val):
            b=button(box,txt,lambda:self.change(val),'nav' if self.flt==val else 'quiet',8)
            b.config(anchor='w');b.pack(fill='x',pady=2)
        for f,t in [('Library','Library'),('Inbox','Inbox    '+str(inbox or 0)),('Saved','Saved    '+str(saved or 0))]:navbtn(self.nav,t,f)
        tk.Frame(self.nav,bg=LINE,height=1).pack(fill='x',padx=5,pady=15)
        label(self.nav,'COLLECTIONS',11,MUTE,True).pack(fill='x',padx=10,pady=(0,6))
        canvas=tk.Canvas(self.nav,bg=SIDE,highlightthickness=0,width=166,height=100)
        canvas.pack(fill='both',expand=True)
        nav=tk.Frame(canvas,bg=SIDE)
        canvas.create_window(0,0,anchor='nw',window=nav,width=167)
        for s in self.sections:navbtn(nav,crop(s,19),(s,))
        nav.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
        for b in [canvas,nav]+nav.winfo_children():
            b.bind('<MouseWheel>',lambda e,c=canvas:c.yview_scroll(-1 if e.delta>0 else 1,'units'))
        if not self.busy and not self.foot.cget('text').startswith(('Scan','Stopped')):self.foot.config(text=f'On this PC   ·   {n} items')
        filters={'Library':('1',()),'Inbox':("section=''",()),'Saved':('saved=1',())}
        section=self.flt[0] if isinstance(self.flt,tuple) else self.flt
        cond,params=filters.get(self.flt,('section=?',(section,)))
        self.head.config(text='My library' if self.flt=='Library' else section)
        self.num=self.db.execute('SELECT count(*) FROM cards WHERE '+cond,params).fetchone()[0]
        gw,gh=max(380,self.grid.winfo_width()),max(400,self.grid.winfo_height())
        cols=max(2,gw//320)
        w=gw//cols-14
        lines=max(1,int((gh+16)/(min(250,w*.48+53))))
        self.per=lines*cols
        pages=max(1,(self.num+self.per-1)//self.per)
        self.page=min(self.page,pages-1)
        rows=self.db.execute('SELECT * FROM cards WHERE '+cond+' ORDER BY coalesce(nullif(custom,\'\'),label) COLLATE NOCASE,id LIMIT ? OFFSET ?',(*params,self.per,self.page*self.per)).fetchall()
        self.pageinfo.config(text=f'{self.num} items    ·    {self.page+1} / {pages}' if rows else '')
        self.prev.config(state='normal' if self.page else 'disabled')
        self.nxt.config(state='normal' if self.page+1<pages else 'disabled')
        if not rows:
            msg=tk.Frame(self.grid,bg=BG);msg.place(relx=.5,rely=.45,anchor='center')
            label(msg,'Start with one folder' if not n else 'No items here yet',23,bold=True).pack(pady=7)
            text='Choose a folder of downloads or projects. Shelf looks inside folders and ZIPs for real screenshots, artwork and README text.' if not n else 'Save a card or use Edit details to place it in a collection.'
            label(msg,text,15,MUTE,wraplength=330).pack(pady=(0,16))
            if not n and not self.busy:button(msg,'+  Add folder',self.pick,'main').pack()
            elif n:button(msg,'View library',lambda:self.change('Library')).pack()
            self.current=None;self.show();return
        h=min(int(w*.58),gh//lines-55)
        for i,r in enumerate(rows):
            f=tk.Frame(self.grid,bg='#1b1e23',highlightthickness=2,highlightbackground=LINE,cursor='hand2')
            f.place(x=(i%cols)*(gw//cols)+3,y=(i//cols)*(h+54)+2,width=w+4,height=h+41)
            cover=draw(f,r,w,h);cover.pack()
            lbl=label(f,('★  ' if r['saved'] else '')+crop(title(r),max(14,(w-30)//9)),15,bold=True)
            lbl.pack(fill='x',padx=10,pady=5)
            self.cards[r['id']]=f
            for widget in (f,cover,lbl):
                widget.config(cursor='hand2')
                widget.bind('<Button-1>',lambda e,k=r['id']:self.select(k))
                widget.bind('<Double-Button-1>',lambda e,p=r['path']:reveal(p))
        self.select(self.current if self.current in self.cards else rows[0]['id'])

    def select(self,k):
        self.current=k
        for ident,w in self.cards.items():w.configure(highlightbackground='#208bff' if ident==k else LINE)
        self.show()

    def lookup(self):
        return self.db.execute('SELECT * FROM cards WHERE id=?',(self.current,)).fetchone()

    def show(self):
        clean_box(self.detail)
        inside=tk.Frame(self.detail,bg=SIDE)
        inside.pack(fill='both',expand=True,padx=16,pady=17)
        r=self.lookup()
        if not r:
            label(inside,'About this library',19,bold=True).pack(fill='x',pady=(10,16))
            for s in ['Your files stay where they are. The library keeps paths, previews and notes locally.','Choose a personal folder you trust. Scans skip common system, dependency and hidden folders.','New cards go to Inbox. Pick a collection to file a card. Saving it also puts it in Saved.','Add the same folder again to refresh. Shelf keeps your titles, notes and chosen covers.']:
                label(inside,s,14,MUTE,wraplength=282).pack(fill='x',pady=(0,15))
            return
        compact=self.root.winfo_height()<745
        actions=tk.Frame(inside,bg=SIDE);actions.pack(side='bottom',fill='x')
        button(actions,'Open folder',lambda:reveal(r['path']),'main').pack(side='bottom',fill='x',pady=(9,0))
        button(actions,'Edit details',self.edit).pack(side='left',expand=True,fill='x')
        button(actions,'★  Saved' if r['saved'] else '☆  Save',self.save).pack(side='right',padx=(8,0))
        draw(inside,r,292,128 if compact else 157).pack(pady=(2,9))
        label(inside,crop(title(r),39 if not compact else 23),19,bold=True,wraplength=285).pack(fill='x')
        label(inside,r['kind']+'    ·    '+crop(r['section'] or 'Inbox',24),13,'#83b9ff').pack(fill='x',pady=(3,7))
        caption='WHY I SAVED IT' if r['memo'] else ('FROM THE README' if r['summary'] and not r['summary'].startswith('Preview unavailable') else 'ABOUT')
        label(inside,caption,11,MUTE,True).pack(fill='x',pady=(3,4))
        label(inside,crop(r['memo'] or r['summary'] or 'Add a note or a screenshot in Edit details.',67 if compact else 132),14,wraplength=284).pack(fill='x',pady=(0,8))
        names=json.loads(r['names'])
        links=json.loads(r['links'])
        section=tk.Frame(inside,bg=SIDE);section.pack(fill='x',pady=(0,4))
        label(section,'FILES   '+str(r['amount']+len(links)),11,MUTE,True).pack(side='left')
        button(section,'View / link',self.associate,'quiet',3).pack(side='right')
        label(inside,path_end(r['path'],40),12,MUTE,wraplength=284).pack(side='bottom',fill='x',pady=8)
        if not compact and not r['chosen']:
            button(inside,'Paste screenshot as cover    Ctrl+V',self.paste,'quiet',4).pack(side='bottom',fill='x')
        show=[('↗  '+Path(p).name) for p in links]+[Path(n).name for n in names]
        for n in show[:(2 if compact else 4)]:
            row=label(inside,crop(n,32),13)
            row.configure(bg='#22262d',padx=9,pady=5)
            row.pack(fill='x',pady=2)

    def paste(self,event=None):
        if self.current is None or self.root.grab_current():return
        image=paste_image(self.root)
        if image:
            with self.db:self.db.execute('UPDATE cards SET chosen=? WHERE id=?',(image,self.current))
            self.render()
        return 'break'

    def save(self):
        with self.db:self.db.execute('UPDATE cards SET saved=1-saved WHERE id=?',(self.current,))
        self.render()

    def modal(self,name):
        pop=tk.Toplevel(self.root,bg=SIDE)
        pop.title(name);pop.transient(self.root);pop.grab_set()
        pop.geometry('+%d+%d'%(max(0,self.root.winfo_rootx()+140),max(0,self.root.winfo_rooty()+20)))
        box=tk.Frame(pop,bg=SIDE)
        box.pack(fill='both',expand=True,padx=22,pady=18)
        return pop,box

    def edit(self):
        r=self.lookup()
        pop,box=self.modal('Edit details')
        label(box,'Display name',13,MUTE,True).pack(fill='x',pady=(0,5))
        field=tk.Entry(box,bg=BG,fg=INK,insertbackground=INK,font=(FACE,-16),bd=5,relief='flat',width=44)
        field.insert(0,title(r));field.pack(fill='x')
        label(box,'Why I saved it',13,MUTE,True).pack(fill='x',pady=(12,5))
        note=tk.Text(box,bg=BG,fg=INK,insertbackground=INK,font=(FACE,-15),width=50,height=3,bd=7,relief='flat',wrap='word')
        note.insert('1.0',r['memo']);note.pack(fill='x')
        label(box,'Choose or type a collection',13,MUTE,True).pack(fill='x',pady=(12,5))
        group=ttk.Combobox(box,values=['Inbox']+self.sections,font=(FACE,-15))
        group.set(r['section'] or 'Inbox');group.pack(fill='x')
        art=[r['chosen']]
        status=label(box,'',13,'#84c3ff');status.pack(fill='x',pady=(13,3))
        def use(existing):
            if existing:
                picked=filedialog.askopenfilename(parent=pop,title='Choose a cover image',filetypes=[('Images','*.jpg *.jpeg *.png *.bmp *.webp *.gif *.tif *.tiff')])
                if not picked:return
                try:im=read_image(limited(Path(picked),MAXPIC))
                except OSError:im=None
                if im is None:return messagebox.showwarning('Could not preview','Try a smaller local JPG or PNG.',parent=pop)
                art[0]=sheet([im])
            else:art[0]=None
            status.configure(text='Your chosen cover' if art[0] else 'Automatic cover')
        def paste():
            raw=paste_image(pop)
            if raw:
                art[0]=raw
                status.configure(text='Screenshot ready. Save changes to apply it.')
        status.configure(text='Your chosen cover' if art[0] else 'Automatic cover')
        bar=tk.Frame(box,bg=SIDE);bar.pack(fill='x')
        button(bar,'Choose cover…',lambda:use(True)).pack(side='left')
        button(bar,'Paste cover',paste).pack(side='left',padx=(6,0))
        button(bar,'Use automatic',lambda:use(False),'quiet').pack(side='left',padx=8)
        label(box,str(r['path']),13,MUTE,wraplength=440).pack(fill='x',pady=14)
        def finish():
            name=simple(field.get())[:175]
            folder=simple(group.get())[:55]
            if folder.casefold()=='inbox':folder=''
            with self.db:self.db.execute('UPDATE cards SET custom=?,memo=?,section=?,chosen=? WHERE id=?',('' if name==r['label'] else name, note.get('1.0','end-1c').strip()[:3000],folder,art[0],r['id']))
            pop.destroy();self.render()
        def forget():
            if messagebox.askyesno('Remove card?','Remove the card and its notes from Shelf? Original files stay in place. Scanning the folder again can recreate the card.',parent=pop):
                with self.db:self.db.execute('DELETE FROM cards WHERE id=?',(r['id'],))
                self.foot.config(text='On this PC');pop.destroy();self.render()
        last=tk.Frame(box,bg=SIDE);last.pack(fill='x')
        button(last,'Save changes',finish,'main').pack(side='right')
        button(last,'Remove card',forget,'quiet').pack(side='left')
        pop.bind('<Escape>',lambda _:pop.destroy());field.focus_set()

    def associate(self):
        r=self.lookup()
        links=json.loads(r['links']);names=json.loads(r['names'])
        pop,box=self.modal('Files and links')
        label(box,crop(title(r),50),18,bold=True).pack(fill='x')
        label(box,'Linked items appear first. Double-click an item to see its folder.',13,MUTE).pack(fill='x',pady=(4,10))
        files=tk.Listbox(box,bg=BG,fg=INK,width=69,height=14,selectbackground=BLUE,highlightthickness=0,bd=4,relief='flat',font=(FACE,-14))
        files.pack(fill='both',expand=True)
        label(box,('Showing the first 80 of '+str(r['amount'])+' files. ' if r['amount']>80 else '')+'Archive members stay inside their archive.',12,MUTE).pack(fill='x',pady=10)
        def refresh():
            files.delete(0,'end')
            for p in links:files.insert('end','Linked    '+path_end(p,63))
            for n in names:files.insert('end',path_end(n,74))
        def open_at(_):
            if not files.curselection():return
            i=files.curselection()[0]
            if i<len(links):return reveal(links[i])
            if r['kind'] in ('Project','Folder'):
                f=Path(r['path'])/names[i-len(links)]
                if f.exists() and not f.is_symlink():return reveal(f)
            return reveal(r['path'])
        def commit():
            with self.db:self.db.execute('UPDATE cards SET links=? WHERE id=?',(json.dumps(links),r['id']))
            refresh();self.show()
        def link():
            for p in filedialog.askopenfilenames(parent=pop,title='Link files from anywhere on your PC'):
                if p not in links:links.append(p)
            commit()
        def unlink():
            if files.curselection() and files.curselection()[0]<len(links):
                links.pop(files.curselection()[0]);commit()
            else:messagebox.showinfo('Unlink','Select a row marked Linked. Files in the original folder stay together.',parent=pop)
        files.bind('<Double-Button-1>',open_at)
        refresh()
        button(box,'+  Link files',link,'main').pack(side='left')
        button(box,'Unlink',unlink,'quiet').pack(side='left',padx=9)
        button(box,'Done',pop.destroy).pack(side='right')
        pop.bind('<Escape>',lambda _:pop.destroy())

    def pick(self):
        if self.busy:return
        p=filedialog.askdirectory(title='Select a folder of projects or downloads',mustexist=True)
        if p:self.start([Path(p)])

    def pick_files(self):
        if self.busy:return
        paths=filedialog.askopenfilenames(title='Select local files or ZIP archives')
        if paths:self.start(list(map(Path,paths)))

    def start(self,paths):
        if self.busy:return
        self.busy=True;self.cancel.clear();self.flt='Library';self.page=0;self.current=None
        self.foot.configure(text='Reading previews…')
        self.add.configure(state='disabled');self.single.configure(state='disabled')
        self.cancel_btn.pack(side='bottom',padx=10,pady=5,fill='x',after=self.foot)
        self.render()
        def run():
            result=Counter()
            try:
                for p in paths:
                    if self.cancel.is_set():break
                    result.update(scan(p,lambda kind,item:self.q.put((kind,item)),self.cancel))
            except Exception:result['errors']+=1
            finally:self.q.put(('finished',result))
        threading.Thread(target=run,daemon=True).start()
        self.scanned=0;self.last_draw=0
        self.root.after(65,self.tick)

    def tick(self):
        done=None
        with self.db:
            for _ in range(32):
                try:action,data=self.q.get_nowait()
                except queue.Empty:break
                if action=='finished':done=data;break
                if action=='item':
                    insert(self.db,data);self.scanned+=1
        if done is not None:
            self.busy=False;self.cancel_btn.pack_forget()
            self.add.configure(state='normal');self.single.configure(state='normal')
            status='Stopped' if self.cancel.is_set() else 'Scan complete'
            if done['limited']:status='Scan limit reached'
            self.foot.config(text=status+'   ·   '+str(self.scanned)+' cards'+('\nSome paths skipped' if done['errors'] else ''))
            self.render()
        else:
            self.foot.config(text='Scanning   ·   '+str(self.scanned)+' cards')
            if time.monotonic()-self.last_draw>1.1:
                self.render();self.last_draw=time.monotonic()
            self.root.after(45,self.tick)

    def close(self):
        self.cancel.set()
        self.db.close();self.root.destroy()

def main():
    root=tk.Tk()
    try:
        app=Shelf(root,database())
        if len(sys.argv)>1:app.start([Path(s).absolute() for s in sys.argv[1:]])
        root.mainloop()
    except (OSError,sqlite3.Error) as exc:
        messagebox.showerror('Shelf',str(exc),parent=root)

if __name__=='__main__':
    main()
