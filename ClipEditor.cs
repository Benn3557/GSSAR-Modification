using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Windows.Forms;
using System.Diagnostics;
using System.Web.Script.Serialization;
using System.Numerics;
using System.Collections.Generic;
using System.Text;
using System.Threading.Tasks;

public class SceneData { public Forest[] forests; public string platform; }
public class Forest { public Tree[] trees; public string name; }
public class Tree { public Branch[] branches; public Clip[] animations; public string name; }
public class Branch { public int parent; public string name; public override string ToString(){return name;} }
public class Clip {
    public string name,file; public float fps; public bool decoded; public int frames,bones;
    public Tree owner; public string label;
    public override string ToString(){return label;}
}
public class Samples {
    public byte[] data;
    public int frames,bones;
    public Samples(string path){
        if(new FileInfo(path).Length>256*1024*1024)throw new IOException("Clip exceeds preview limit");
        data=File.ReadAllBytes(path);
        if(data.Length<20 || Encoding.ASCII.GetString(data,0,4)!="SANM")throw new IOException("Expected a SANM animation");
        frames=BitConverter.ToInt32(data,8); bones=BitConverter.ToInt32(data,12);
        if(frames<1 || bones<1 || bones>4096 || 20L+40L*frames*bones>data.Length)throw new IOException("Invalid frame or bone count");
        int end=16+40*frames*bones;
        if(BitConverter.ToUInt32(data,end)!=0 && end+4+bones*frames>data.Length)throw new IOException("Incomplete visibility stream");
        for(int p=16;p<end;p+=4)if(!(Math.Abs(BitConverter.ToSingle(data,p))<=1e12f))throw new IOException("Invalid transform");
    }
    public float Get(int f,int b,int c){return BitConverter.ToSingle(data,16+40*(f*bones+b)+4*c);}
    public void Set(int f,int b,int c,float val){Buffer.BlockCopy(BitConverter.GetBytes(val),0,data,16+40*(f*bones+b)+4*c,4);}
    public Matrix4x4[] Pose(int f,Branch[] rig){
        var m=new Matrix4x4[bones];
        for(int i=0;i<bones;i++){
            var q=new Quaternion(Get(f,i,3),Get(f,i,4),Get(f,i,5),Get(f,i,6));
            m[i]=Matrix4x4.CreateScale(Get(f,i,7),Get(f,i,8),Get(f,i,9))*
                Matrix4x4.CreateFromQuaternion(q.LengthSquared()>1e-10f?Quaternion.Normalize(q):Quaternion.Identity)*
                Matrix4x4.CreateTranslation(Get(f,i,0),Get(f,i,1),Get(f,i,2));
        }
        var state=new byte[bones];
        for(int i=0;i<bones;i++)Resolve(i,m,state,rig);
        return m;
    }
    static void Resolve(int i,Matrix4x4[] m,byte[] state,Branch[] rig){
        if(state[i]==2)return;
        if(state[i]==1)throw new IOException("Cyclic skeleton");
        state[i]=1;
        int p=rig[i].parent;
        if(p>=0 && p<m.Length && p!=i){Resolve(p,m,state,rig);m[i]*=m[p];}
        state[i]=2;
    }
}
class Canvas : Panel {public Canvas(){DoubleBuffered=true;ResizeRedraw=true;}}
class ClipEditor:Form {
    ComboBox clips=new ComboBox(), bones=new ComboBox(), channel=new ComboBox();
    TrackBar time=new TrackBar();
    Canvas canvas=new Canvas();
    Label status=new Label();
    TextBox value=new TextBox();
    Timer timer=new Timer();
    Samples anim; Clip clip;
    string folder; float yaw=.45f,pitch=.15f,scale=1;Vector3 center;
    Point prev;bool dirty;
    static string root=AppDomain.CurrentDomain.BaseDirectory;
    static string probe=File.Exists(Path.Combine(root,"gssar_probe.exe")) ? Path.Combine(root,"gssar_probe.exe") : Path.GetFullPath(Path.Combine(root,@"..\S&SASR Tools\3D Viewer\GSSAR_release_20260930\GSSAR\gssar_probe.exe"));
    static List<Clip> Read(string dir){
        var js=new JavaScriptSerializer{MaxJsonLength=64000000};
        SceneData scene=js.Deserialize<SceneData>(File.ReadAllText(Path.Combine(dir,"scene.json")));
        if(scene.platform!="pc")throw new IOException("Expected a PC scene");
        var result=new List<Clip>();
        foreach(var forest in scene.forests)foreach(var tree in forest.trees)foreach(var a in tree.animations??new Clip[0]){
            if(!a.decoded || String.IsNullOrEmpty(a.file) || a.bones<1 || a.bones>tree.branches.Length)continue;
            a.owner=tree;a.label=forest.name+" / "+tree.name+" / "+a.name;result.Add(a);
        }
        return result;
    }
    static string Export(string path){
        if(!String.Equals(Path.GetExtension(path),".zif",StringComparison.OrdinalIgnoreCase)|| !File.Exists(Path.ChangeExtension(path,".zig")))throw new IOException("Choose a PC ZIF with its ZIG companion.");
        using(var sha=System.Security.Cryptography.SHA256.Create())using(var input=File.OpenRead(path)){
            if(Path.GetFileNameWithoutExtension(path).ToLowerInvariant()=="seasidehill_hardwii" || BitConverter.ToString(sha.ComputeHash(input)).Replace("-","")=="F767731E04638A2BCC37EC4ED4004A07402B7E444049D7E3BED8DB4291D4F592")throw new IOException("Known loader crash. Skipping this scene.");
        }
        var dir=Path.Combine(root,"build","clips",Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var info=new ProcessStartInfo(probe,"unity-export sif \""+path+"\" \""+dir+"\""){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=dir};
        using(var p=Process.Start(info)){
            while(!p.WaitForExit(100)){p.Refresh();if(p.PrivateMemorySize64>2500000000L || (DateTime.Now-p.StartTime).TotalSeconds>90){p.Kill();throw new IOException("Stopped loader at preview limit");}}
            if(p.ExitCode!=0)throw new IOException("GSSAR export failed");
        }
        return dir;
    }
    bool Confirm(){return !dirty || MessageBox.Show("Discard unsaved clip edits?","GSSAR",MessageBoxButtons.YesNo)==DialogResult.Yes;}
    void Try(Action a){try{a();}catch(Exception e){timer.Stop();MessageBox.Show(e.Message,"GSSAR");}}
    void Button(FlowLayoutPanel row,string title,Action a){
        var b=new Button{Text=title,AutoSize=true,Height=30,BackColor=Color.FromArgb(52,68,85),FlatStyle=FlatStyle.Flat};
        b.FlatAppearance.BorderSize=0;b.Click+=delegate{Try(a);};row.Controls.Add(b);
    }
    async void Open(){
        timer.Stop();
        using(var d=new OpenFileDialog{Filter="PC asset|*.zif",InitialDirectory=Path.GetFullPath(Path.Combine(root,@"..\ASR Loose\Resource\Racers"))}){
            if(d.ShowDialog()!=DialogResult.OK || !Confirm())return;
            Enabled=false;status.Text="Reading "+d.FileName;
            try{
                string next=await Task.Run(()=>Export(d.FileName));
                var list=Read(next);
                if(list.Count==0)throw new IOException("No supported clips in this file");
                folder=next;dirty=false;clips.DataSource=list;LoadClip();
            }catch(Exception e){MessageBox.Show(e.Message);status.Text="Could not open scene";}
            finally{Enabled=true;}
        }
    }
    void LoadClip(){
        var c=clips.SelectedItem as Clip;if(c==null)return;
        var a=new Samples(Path.Combine(folder,c.file));
        if(a.bones!=c.bones)throw new IOException("Inconsistent skeleton");
        clip=c;anim=a;dirty=false;timer.Stop();time.Value=0;time.Maximum=a.frames-1;
        bones.DataSource=c.owner.branches.Take(a.bones).ToArray();
        timer.Interval=Math.Max(1,(int)Math.Round(1000/Math.Max(1,c.fps)));
        Fit();RefreshFrame();
    }
    void Fit(){
        var p=anim.Pose(time.Value,clip.owner.branches).Select(x=>x.Translation).ToArray();
        center=(p.Aggregate(Vector3.Min)+p.Aggregate(Vector3.Max))*.5f;
        scale=.42f/Math.Max(.001f,p.Max(v=>(v-center).Length()));
    }
    void RefreshFrame(){
        if(anim==null||bones.SelectedIndex<0||channel.SelectedIndex<0)return;
        value.Text=anim.Get(time.Value,bones.SelectedIndex,channel.SelectedIndex).ToString("R");
        status.Text=String.Format("  Frame {0} / {1}     {2} bones     {3} fps     {4}     Drag to rotate, wheel to zoom",time.Value+1,anim.frames,anim.bones,clip.fps,dirty?"Modified":"Skeleton preview");
        canvas.Invalidate();
    }
    void Draw(object sender,PaintEventArgs e){
        if(anim==null){e.Graphics.DrawString("Open a PC racer ZIF to inspect its animation clips.",Font,Brushes.LightSteelBlue,30,30);return;}
        var rig=clip.owner.branches;
        var rot=Matrix4x4.CreateRotationY(yaw)*Matrix4x4.CreateRotationX(pitch);
        float s=scale*Math.Min(canvas.Width,canvas.Height);
        var pts=anim.Pose(time.Value,rig).Select(m=>Vector3.Transform(m.Translation-center,rot)).Select(v=>new PointF(canvas.Width/2+s*v.X,canvas.Height/2-s*v.Y)).ToArray();
        e.Graphics.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        for(int i=0;i<pts.Length;i++){
            int p=rig[i].parent;
            if(p>=0 && p<pts.Length)e.Graphics.DrawLine(Pens.LightSteelBlue,pts[i],pts[p]);
            e.Graphics.FillEllipse(Brushes.Turquoise,pts[i].X-3,pts[i].Y-3,6,6);
        }
        if(bones.SelectedIndex>=0){var pt=pts[bones.SelectedIndex];e.Graphics.FillEllipse(Brushes.Orange,pt.X-5,pt.Y-5,10,10);}
    }
    ClipEditor(){
        Text="GSSAR   /   PC animation clips";Width=1100;Height=740;MinimumSize=new Size(960,500);
        Font=new Font("Segoe UI",10);BackColor=Color.FromArgb(27,36,47);ForeColor=Color.White;
        var top=new FlowLayoutPanel{Dock=DockStyle.Top,Height=88,Padding=new Padding(8)};
        var bar=new FlowLayoutPanel{Dock=DockStyle.Top,Height=42,Padding=new Padding(8,0,0,0)};
        canvas.Dock=DockStyle.Fill;canvas.BackColor=Color.FromArgb(16,23,32);
        time.Dock=DockStyle.Bottom;time.TickStyle=TickStyle.None;time.Height=36;status.Dock=DockStyle.Bottom;status.Height=32;
        Controls.AddRange(new Control[]{canvas,time,status,bar,top});
        Button(top,"Open ZIF",Open);
        foreach(var c in new[]{clips,bones,channel})c.DropDownStyle=ComboBoxStyle.DropDownList;
        clips.Width=600;top.Controls.Add(clips);top.SetFlowBreak(clips,true);
        Button(top,"Play / pause",()=>{if(anim!=null)timer.Enabled=!timer.Enabled;});
        Button(top,"Fit",()=>{if(anim!=null){Fit();canvas.Invalidate();}});
        Button(top,"Import SANM",()=>{
            timer.Stop();if(anim==null || !Confirm())return;
            using(var d=new OpenFileDialog{Filter="GSSAR sample clip|*.sanim"}){
                if(d.ShowDialog()!=DialogResult.OK)return;
                var a=new Samples(d.FileName);
                if(a.bones!=anim.bones)throw new IOException("Bone count mismatch");
                if(MessageBox.Show("The bone order must match this rig. Use the current rig and playback rate?","Import",MessageBoxButtons.YesNo)!=DialogResult.Yes)return;
                anim=a;dirty=true;time.Value=0;time.Maximum=a.frames-1;Fit();RefreshFrame();
            }
        });
        Button(top,"Save SANM as...",()=>{
            if(anim==null)return;
            using(var d=new SaveFileDialog{Filter="GSSAR sample clip|*.sanim",DefaultExt="sanim"}){
                if(d.ShowDialog()==DialogResult.OK){File.WriteAllBytes(d.FileName,anim.data);dirty=false;RefreshFrame();}
            }
        });
        bones.Width=270;channel.Width=140;value.Width=145;
        channel.DataSource="Position X,Position Y,Position Z,Rotation X,Rotation Y,Rotation Z,Rotation W,Scale X,Scale Y,Scale Z".Split(',');
        bar.Controls.AddRange(new Control[]{bones,channel,value});
        Button(bar,"Set frame",()=>{
            if(anim==null)return;
            timer.Stop();float v=float.Parse(value.Text);
            if(!(Math.Abs(v)<=1000000))throw new IOException("Value out of range");
            anim.Set(time.Value,bones.SelectedIndex,channel.SelectedIndex,v);dirty=true;RefreshFrame();
        });
        clips.SelectionChangeCommitted+=delegate{if(!Confirm()){clips.SelectedItem=clip;return;}Try(LoadClip);};
        bones.SelectedIndexChanged+=delegate{RefreshFrame();};channel.SelectedIndexChanged+=delegate{RefreshFrame();};
        timer.Tick+=delegate{time.Value=(time.Value+1)%anim.frames;};time.ValueChanged+=delegate{RefreshFrame();};
        time.MouseDown+=delegate{timer.Stop();};value.Enter+=delegate{timer.Stop();};
        canvas.Paint+=Draw;canvas.MouseDown+=(o,e)=>{prev=e.Location;canvas.Focus();};
        canvas.MouseMove+=(o,e)=>{if(e.Button==MouseButtons.Left){yaw+=(e.X-prev.X)*.01f;pitch+=(e.Y-prev.Y)*.01f;prev=e.Location;canvas.Invalidate();}};
        canvas.MouseWheel+=(o,e)=>{scale=Math.Max(.000001f,Math.Min(10000,scale*(e.Delta>0?1.12f:.89f)));canvas.Invalidate();};
        FormClosing+=(o,e)=>{e.Cancel=!Confirm();};
    }
    [STAThread] static int Main(string[] args){
        if(args.Length==2 && args[0]=="--test"){
            try{
                var testFolder=Directory.Exists(args[1])?Path.GetFullPath(args[1]):Export(Path.GetFullPath(args[1]));var list=Read(testFolder);
                Application.EnableVisualStyles();
                using(var ui=new ClipEditor()){
                    ui.CreateControl();ui.folder=testFolder;ui.clips.DataSource=list;
                    ui.clips.BindingContext=new BindingContext();ui.clips.SelectedIndex=0;
                    ui.LoadClip();ui.time.Value=ui.time.Maximum;
                    using(var img=new Bitmap(900,480))using(var g=System.Drawing.Graphics.FromImage(img)){
                        ui.Draw(ui,new PaintEventArgs(g,new Rectangle(0,0,900,480)));
                    }
                }
                int count=0;
                foreach(var c in list){
                    var a=new Samples(Path.Combine(testFolder,c.file));
                    a.Pose(0,c.owner.branches);a.Pose(a.frames-1,c.owner.branches);
                    float v=a.Get(0,0,0);a.Set(0,0,0,123);if(a.Get(0,0,0)!=123)return 2;a.Set(0,0,0,v);
                    if(!a.data.SequenceEqual(File.ReadAllBytes(Path.Combine(testFolder,c.file))))return 3;
                    count++;
                }
                File.WriteAllText(Path.Combine(root,"clip-test.txt"),args[1]+"   "+count+" clips checked");return count>0?0:4;
            }catch(Exception ex){File.WriteAllText(Path.Combine(root,"clip-test.txt"),ex.ToString());return 1;}
        }
        Application.EnableVisualStyles();Application.Run(new ClipEditor());return 0;
    }
}

