// Windows x64, .NET Framework 4.8. Build with windows/build.ps1.
using System;
using System.IO;
using System.Text;
using System.Drawing;
using System.Diagnostics;
using System.IO.Compression;
using System.Net;
using System.Threading;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

[assembly: AssemblyTitle("AI Voice Generator")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyProduct("AI Voice Generator")]

class VoiceWindow : Form {
    static readonly string root = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "VoiceData");
    static string FileAt(string path) { return Path.Combine(root, path); }
    const string PythonZip = "python-3.13.7-embed-amd64.zip";
    const string PythonHash = "f6cca216a359be84797cabb54149ce5e062afb16cc7567eb7fc51cacb2d86b65";
    readonly Button start = new Button(), open = new Button(), files = new Button(), stop = new Button();
    readonly ComboBox engine = new ComboBox();
    readonly TextBox output = new TextBox();
    readonly Label status = new Label();
    volatile Process current;
    volatile bool busy, closing, cancel;
    string url;
    static string Hash(string path) {
        using (var sha = SHA256.Create())
        using (var file = File.OpenRead(path)) return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","").ToLowerInvariant();
    }
    static void Unpack(Stream data, string folder) {
        string prefix = Path.GetFullPath(folder) + Path.DirectorySeparatorChar;
        using (var z = new ZipArchive(data, ZipArchiveMode.Read)) {
            foreach (var item in z.Entries) {
                if (item.Name.Length == 0) continue;
                string path = Path.GetFullPath(Path.Combine(folder,item.FullName));
                if (!path.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var src = item.Open())
                using (var dest = File.Create(path+".installing")) src.CopyTo(dest);
                if (File.Exists(path)) {
                    if (Hash(path)==Hash(path+".installing")) File.Delete(path+".installing");
                    else { File.Copy(path+".installing",path,true);File.Delete(path+".installing"); }
                } else File.Move(path+".installing",path);
            }
        }
    }
    static void Payload() {
        Directory.CreateDirectory(root);
        using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.zip")) Unpack(data,root);
        Directory.CreateDirectory(FileAt("runtime"));
        foreach (string f in new []{"sitecustomize.py","python313._pth"})
            File.Copy(FileAt(@"windows\"+f),FileAt(@"runtime\"+f),true);
    }
    static string Python() {return FileAt(@"runtime\python.exe");}
    static void InstallPython(Action<string> log) {
        if(File.Exists(Python()) && File.Exists(FileAt(@"runtime\python313.zip"))) return;
        log("下载并校验 Windows Python 3.13.7 …");
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        string dest = FileAt(@"downloads\"+PythonZip);
        Directory.CreateDirectory(FileAt("downloads"));
        if (!File.Exists(dest) || Hash(dest)!=PythonHash) {
            using (var client = new WebClient()) {
                string address = "https://www.python.org/ftp/python/3.13.7/"+PythonZip;
                try {client.DownloadFile(address,dest);}
                catch(WebException) {client.Proxy=null;client.DownloadFile(address,dest);}
            }
        }
        if(Hash(dest)!=PythonHash) throw new InvalidDataException("Python 校验失败，请重新下载。");
        using (var data=File.OpenRead(dest)) Unpack(data, FileAt("runtime"));
        File.Copy(FileAt(@"windows\python313._pth"),FileAt(@"runtime\python313._pth"),true);
    }
    static ProcessStartInfo Info(string args, bool gpu) {
        var s = new ProcessStartInfo(Python(), "-B -X utf8 -u "+args);
        s.WorkingDirectory=root;
        s.CreateNoWindow=true; s.UseShellExecute=false;
        s.EnvironmentVariables["AVG_BACKEND"]=gpu?"cuda":"cpu";
        s.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
        s.EnvironmentVariables.Remove("PYTHONHOME");
        s.EnvironmentVariables.Remove("PYTHONPATH");
        s.RedirectStandardOutput=true; s.RedirectStandardError=true;
        s.StandardOutputEncoding=Encoding.UTF8; s.StandardErrorEncoding=Encoding.UTF8;
        return s;
    }
    void Ui(Action fn) {
        if (!closing && IsHandleCreated) try {BeginInvoke(fn);} catch(InvalidOperationException){}
    }
    void Log(string line) {
        if (String.IsNullOrWhiteSpace(line)) return;
        Ui(delegate {
            if(output.TextLength>40000) output.Text=output.Text.Substring(20000);
            output.AppendText(line+Environment.NewLine);
            if(line.StartsWith("http://127.0.0.1:")) {
                Uri dest;
                if(Uri.TryCreate(line, UriKind.Absolute, out dest) && dest.Host=="127.0.0.1") {
                    url = line; open.Enabled=true;
                    status.Text = "已启动   "+line;
                    try { Process.Start(line); } catch (Exception) { Log("请复制上方网址到浏览器。"); }
                }
            }
        });
    }
    int Run(string args, bool gpu) {
        if (cancel) return -1;
        using(var p = new Process()) {
            p.StartInfo=Info(args,gpu);
            p.OutputDataReceived += (sender,e)=>Log(e.Data);
            p.ErrorDataReceived += (sender,e)=>Log(e.Data);
            p.Start();
            current=p;
            p.BeginOutputReadLine();p.BeginErrorReadLine();
            if(cancel) Kill();
            p.WaitForExit();
            current=null;
            return p.ExitCode;
        }
    }
    void Kill() {
        var target=current;
        if(target==null) return;
        try {
            if(target.HasExited) return;
            if(target.StartInfo.Arguments.Contains("launch.py")) {
                File.WriteAllText(FileAt("stop-"+target.Id+".request"),"stop");
                if(target.WaitForExit(5000)) return;
            }
            if(!target.HasExited) target.Kill();
        } catch(Exception e) {Log(e.Message);}
    }
    static string Marker(bool gpu) {return FileAt(@"runtime\"+(gpu?"cuda":"cpu")+".ready");}
    static bool Ready(bool gpu) {
        return File.Exists(Marker(gpu)) && File.Exists(Python()) &&
            File.Exists(FileAt(@"models\IndexTTS-2.5-8bit\model_manifest.json")) &&
            File.Exists(FileAt(@".install\ffmpeg\ffmpeg.exe")) &&
            File.Exists(FileAt(@"runtime\"+(gpu?"cuda":"cpu")+@"\mlx\mlx.dll"));
    }
    void Launch(bool gpu) {
        try {
            if (!Ready(gpu)) {
                InstallPython(Log);
                if(Run(@"windows\setup.py"+(gpu?" --cuda":""),false)!=0) throw new Exception("组件准备未完成。可再次启动以继续下载。");
            }
            if (cancel) return;
            if(gpu && !File.Exists(Marker(false))) File.WriteAllText(Marker(false),"1.0.0");
            Log("检查运行组件与计算设备 …");
            if(Run(@"windows\check.py",gpu)!=0) throw new Exception(gpu?"显卡不可用。请切换 CPU 模式或更新驱动。":"运行组件检查失败，请查看上方提示。");
            File.WriteAllText(Marker(gpu),"1.0.0");
            Log("打开本机工作台 …");
            int code=Run("launch.py --no-browser"+(gpu?"":" --cpu"),gpu);
            if(code!=0 && !cancel) throw new Exception("服务异常退出，请检查上方日志。");
        } catch(Exception e) {if(!cancel)Log("启动失败  "+e.Message);}
        finally {
            Ui(delegate {busy=false; start.Enabled=engine.Enabled=true; stop.Enabled=false;
                open.Enabled=false;status.Text=cancel?"已停止":"服务已退出，请查看上方日志";});
        }
    }
    void Begin() {
        bool gpu=engine.SelectedIndex==1;
        if(busy) return;
        if(!Ready(gpu) && MessageBox.Show("首次准备需要联网下载依赖和模型，并在本地进行转换。建议保留 30 GB 空间。\n请阅读软件目录内的模型许可，并仅使用有权使用的音频。\n\n同意许可并继续安装？","首次运行",MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK) return;
        busy=true;cancel=false;open.Enabled=start.Enabled=engine.Enabled=false;stop.Enabled=true;
        status.Text="正在准备，请保留本窗口 …";
        output.Clear();
        ThreadPool.QueueUserWorkItem(delegate { Launch(gpu); });
    }
    void StopApp() {
        cancel=true;Kill();
    }
    Control Put(Control c,string text,int x,int y,int w,int h) {
        c.Text=text;c.SetBounds(x,y,w,h); Controls.Add(c);return c;
    }
    VoiceWindow() {
        Text="AI Voice Generator   ·   本地语音工作台";
        StartPosition=FormStartPosition.CenterScreen;
        ClientSize=new Size(700,436); MaximizeBox=false;FormBorderStyle=FormBorderStyle.FixedDialog;
        BackColor=Color.White; Font=new Font("Microsoft YaHei UI",10);
        Put(new Label(),"AI Voice Generator",24,17,500,39).Font=new Font("Segoe UI",19,FontStyle.Bold);
        var help=Put(new LinkLabel(),"许可与说明",570,31,106,26);
        help.Click+=(s,e)=>Process.Start(FileAt(@"licenses\IndexTTS-2.5.txt"));
        Put(new Label(),"选择计算设备，启动后将自动在浏览器打开本机工作台。",26,68,651,26);
        Put(engine,"",26,104,231,35);
        engine.DropDownStyle=ComboBoxStyle.DropDownList;
        engine.Items.AddRange(new string[]{"CPU   ·   通用模式","NVIDIA   ·   CUDA 12"});
        engine.SelectedIndex=Ready(true) && File.Exists(Path.Combine(Environment.SystemDirectory,"nvcuda.dll")) ? 1 : 0;
        Put(start,"启动",272,101,95,36);start.Click+=(s,e)=>Begin();
        Put(open,"打开工作台",378,101,108,36);open.Enabled=false;open.Click+=(s,e)=>Process.Start(url);
        Put(files,"输出目录",497,101,98,36);files.Click+=(s,e)=>{Directory.CreateDirectory(FileAt("outputs"));Process.Start(FileAt("outputs"));};
        Put(stop,"停止",605,101,70,36);stop.Enabled=false;stop.Click+=(s,e)=>StopApp();
        Put(status,"准备就绪",26,154,652,28);status.ForeColor=Color.FromArgb(44,86,125);
        output.Multiline=true;output.ReadOnly=true;output.ScrollBars=ScrollBars.Vertical;output.BackColor=Color.FromArgb(246,248,252);
        Put(output,"",26,188,648,197);output.AppendText("数据目录  "+root+"\r\nCPU 适用于无独立显卡的电脑。首次安装完毕后可离线运行。");
        Put(new Label(),"1.0.0     关闭此窗口会停止本次启动的服务，请先保存编辑。",26,400,650,27).ForeColor=Color.DimGray;
        FormClosing+=(s,e)=>{
            if (busy && !cancel && MessageBox.Show("停止本次服务并退出？正在进行的任务将中断。","退出",MessageBoxButtons.YesNo)!=DialogResult.Yes) {e.Cancel=true;return;}
            closing=true;StopApp();
        };
    }
    [STAThread] static int Main(string[] args) {
        try {
            if (Environment.Is64BitOperatingSystem==false) throw new Exception("需要 64 位 Windows。");
            string mutexName="Local\\AI-Voice-"+BitConverter.ToString(SHA256.Create().ComputeHash(Encoding.UTF8.GetBytes(root.ToLowerInvariant()))).Replace("-","");
            using(var mutex=new Mutex(false,mutexName)) {
                try {if(!mutex.WaitOne(0)) { MessageBox.Show("本目录的启动器已经打开。");return 1; }} catch(AbandonedMutexException){}
                Payload();
                if(Array.IndexOf(args,"--extract-only")>=0)return 0;
                if(Array.IndexOf(args,"--check")>=0) {
                    bool gpu=Array.IndexOf(args,"--cuda")>=0;
                    using(var p=Process.Start(Info(@"windows\check.py",gpu))) {
                        var err=p.StandardError.ReadToEndAsync();
                        string log=p.StandardOutput.ReadToEnd()+err.Result;
                        p.WaitForExit();File.WriteAllText(FileAt("check.log"),log);
                        return p.ExitCode;
                    }
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new VoiceWindow());
                GC.KeepAlive(mutex);
            }
            return 0;
        } catch(Exception ex) {
            if(args.Length==0) MessageBox.Show(ex.Message+"\n请将程序放在可写、路径较短的磁盘目录。","AI Voice Generator");
            return 2;
        }
    }
}
