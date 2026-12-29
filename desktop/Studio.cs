using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

class Row {
    public string key, state, detail, action;
}
class Report {
    public string run, commit, @base, verdict, policy, created, error, progress;
    public Row[] checks;
    public string[] hints;
    public Dictionary<string,string> tools;
    public double seconds;
    public int changed;
}
class Studio {
    static readonly string[] Keys = {"snapshot", "history", "static", "tests"};
    static readonly string[] Titles = {"提交与工作区", "提交历史", "代码静态扫描", "自动化测试"};
    static readonly string[] Notes = {"确认版本及工作区状态", "检查新增历史中的敏感信息", "检查全部已跟踪的 Python 文件", "运行 pytest 并核对 JUnit 报告"};
    static readonly string[] States = {"pass", "block", "incomplete"};
    static readonly string[] Labels = {"通过", "阻断", "待补证"};
    static readonly string[] Colors = {"#097464", "#AC3547", "#97520C"};
    static readonly string[] Pale = {"#D8F3E9", "#FCE2E6", "#FDEBCD"};
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 65536 };
    readonly string cache = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AI_Tese", "Studio", "runs");
    readonly Grid view;
    readonly Window window;
    readonly string[] target;
    Report current;
    bool running;

    static string Resource(string name) {
        using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(name)))
            return reader.ReadToEnd().Trim();
    }
    static Brush Paint(string color) { return (Brush)new BrushConverter().ConvertFromString(color); }
    T Get<T>(string name) where T:FrameworkElement { return (T)view.FindName(name); }
    void Text(string id, string value) { Get<TextBlock>(id).Text = value; }
    static TextBlock Label(string s, string color, double size) {
        return new TextBlock {Text=s, FontSize=size, Foreground=Paint(color), VerticalAlignment=VerticalAlignment.Center,
                              TextWrapping=TextWrapping.Wrap};
    }
    Studio() {
        view = (Grid)XamlReader.Parse(Resource("Studio.xaml"));
        window = new Window {Title="AI_Tese  ·  质量助手", Content=view, Width=1070, Height=807,
            MinHeight=585, MinWidth=890, WindowStartupLocation=WindowStartupLocation.CenterScreen};
        target = Resource("Target.txt").Split(new[]{'\r','\n'}, StringSplitOptions.RemoveEmptyEntries);
        if ((target.Length != 2 && target.Length != 4) || !Regex.IsMatch(target[0], @"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
            || !Regex.IsMatch(target[1], @"^/[a-zA-Z0-9_./-]+$")) throw new InvalidDataException();
        if(Linked()) Text("Link","v0.1  ·  DeepSeek 可选");
        Get<Button>("Explain").Click += async (s,e) => await Explain();
        Text("Host","WSL  /  " + target[0]);
        Text("Advice","先保存并提交要检查的变更。点击开始后会在 WSL 中运行此仓库的测试，请确认当前代码可信。");
        Get<Button>("Run").Click += async (s,e) => await Start();
        Get<Button>("Export").Click += (s,e) => Export();
        window.Closing += (s,e) => {
            if (running) {
                e.Cancel=true;
                MessageBox.Show("正在处理任务，请等待任务结束或超时后关闭。","质量助手");
            }
        };
        Draw(null,-1);
        Recent();
    }
    static string Short(string value) { return String.IsNullOrEmpty(value) ? "未确认" : value.Substring(0,8); }
    static DateTime When(Report r) { return DateTimeOffset.Parse(r.created).LocalDateTime; }

    static void Validate(Report r) {
        if (r==null || r.policy!="self-check/1" || r.checks==null || r.checks.Length!=4 ||
            r.hints==null || r.tools==null || !Regex.IsMatch(r.run, "^G_[a-f0-9]{32}$") ||
            !Regex.IsMatch(r.commit, "^([a-f0-9]{40}|[a-f0-9]{64})?$") ||
            !Regex.IsMatch(r.@base, "^([a-f0-9]{40}|[a-f0-9]{64})?$")) throw new InvalidDataException();
        When(r);
        for(int i=0;i<4;i++) {
            var x=r.checks[i];
            if (x.key!=Keys[i] || !States.Contains(x.state) || x.detail==null || x.action==null) throw new InvalidDataException();
        }
        string expected=r.checks.Any(x=>x.state=="block") ? "block":
            r.checks.All(x=>x.state=="pass") ? "pass":"incomplete";
        if (r.verdict!=expected || (expected=="pass" && (r.commit=="" || r.@base=="" || r.commit==r.@base)))
            throw new InvalidDataException();
    }
    void Draw(Report r, int active) {
        var panel=Get<StackPanel>("Rows");
        panel.Children.Clear();
        for (int i=0;i<4;i++) {
            var line=new DockPanel {Margin=new Thickness(0,10,0,10)};
            var n=Label("0"+(i+1), "#67869A",12);
            n.Width=32; n.FontFamily=new FontFamily("Consolas");
            line.Children.Add(n);
            var title=Label(Titles[i],"#1B3447",14);
            title.Width=120; title.FontWeight=FontWeights.SemiBold;
            line.Children.Add(title);
            int state=r==null ? -1:Array.IndexOf(States,r.checks[i].state);
            string status=state>=0 ? Labels[state]:i==active ? "进行中":i<active ? "已执行":"待检查";
            var badge=new Border {Background=Paint(state>=0 ? Pale[state]: i==active ? "#CFE5FF":"#EEF3F7"),
                CornerRadius=new CornerRadius(5), Padding=new Thickness(10,4,10,4),
                Child=Label(status, state>=0 ? Colors[state]:"#456786",12)};
            DockPanel.SetDock(badge,Dock.Right); line.Children.Add(badge);
            line.Children.Add(Label(r==null ? Notes[i]:r.checks[i].detail,"#49647A",13));
            if (i>0) panel.Children.Add(new Border {Height=1,Background=Paint("#EAF0F4")});
            panel.Children.Add(line);
        }
    }
    void Recent() {
        var panel=Get<StackPanel>("History");
        panel.Children.Clear();
        if (Directory.Exists(cache)) {
            foreach(string file in Directory.GetFiles(cache,"G_*.json").OrderByDescending(File.GetLastWriteTimeUtc).Take(12)) {
                try {
                    if (new FileInfo(file).Length>65536) continue;
                    var r=json.Deserialize<Report>(File.ReadAllText(file));
                    Validate(r);
                    int state=Array.IndexOf(States,r.verdict);
                    var lines=new StackPanel {Width=151};
                    lines.Children.Add(Label(Short(r.commit)+"     "+Labels[state],Pale[state],13));
                    lines.Children.Add(Label(When(r).ToString("MM-dd    HH:mm:ss"),"#AFCBDA",12));
                    var b=new Button {Content=lines, Margin=new Thickness(0,0,0,6), Padding=new Thickness(12,10,12,10),
                        Background=Paint(current!=null && current.run==r.run ? "#315568":"#19394C")};
                    b.Click += (s,e) => { if(!running) { Show(r,true); Recent(); } };
                    panel.Children.Add(b);
                } catch(Exception) { continue; }
            }
        }
        Text("Count",panel.Children.Count.ToString());
        if (panel.Children.Count==0) panel.Children.Add(Label("首轮完成后可在这里回看。","#9FBBC9",12));
    }
    bool Linked() { return target.Length==4 && File.Exists(target[2]) && File.Exists(target[3]); }
    string Saved(Report r) { return Path.Combine(cache,r.run+".txt"); }
    void Note(string message) {
        Text("AI",message);
        Get<TextBlock>("AI").Visibility=String.IsNullOrEmpty(message)? Visibility.Collapsed:Visibility.Visible;
    }
    static string Summary(Report r) {
        Validate(r);
        var description=new List<string>();
        for(int i=0;i<4;i++) {
            var row=r.checks[i];
            description.Add(Titles[i]+" "+Labels[Array.IndexOf(States,row.state)]);
        }
        Match m=Regex.Match(r.checks[2].detail,@"^([0-9]{1,7}) 高 · ([0-9]{1,7}) 中 · ([0-9]{1,7}) 低$");
        if(m.Success) description.Add("静态提示（高、中、低）"+m.Groups[1].Value+"、"+m.Groups[2].Value+"、"+m.Groups[3].Value);
        m=Regex.Match(r.checks[3].detail,@"^([0-9]{1,7}) 项 · ([0-9]{1,7}) 失败或错误 · ([0-9]{1,7}) 跳过$");
        if(m.Success) description.Add("测试（共计、失败或错误、跳过）"+m.Groups[1].Value+"、"+m.Groups[2].Value+"、"+m.Groups[3].Value);
        return "请用普通用户能懂的中文解释本地质量预检。用三句纯文本说明风险、下一步和局限，总计不超过150字。不要给出命令、网址或合并授权，不臆测未提供的检查。此次不含线上、容器和依赖审计。"+String.Join("。",description)+"。";
    }
    string Review(Report r) {
        string prompt=Summary(r);
        string script=target[3];
        string task="gate-"+r.run.Substring(2,16);
        var start=new ProcessStartInfo(target[2],"-B -I \""+script+"\" --direct --task "+task+" \""+prompt+"\"") {
            WorkingDirectory=Path.Combine(Path.GetDirectoryName(script),"工作台"),
            CreateNoWindow=true, UseShellExecute=false, RedirectStandardOutput=true, RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8
        };
        using(var p=Process.Start(start)) {
            p.ErrorDataReceived+=(s,e)=>{};
            p.BeginErrorReadLine();
            string advice=p.StandardOutput.ReadToEnd().Trim();
            p.WaitForExit();
            if(p.ExitCode!=0 || advice.Length==0 || advice.Length>2500) throw new InvalidDataException();
            Directory.CreateDirectory(cache);
            File.WriteAllText(Saved(r),advice,Encoding.UTF8);
            return advice;
        }
    }
    async Task Explain() {
        if(running || current==null || !Linked()) return;
        if(MessageBox.Show(window,"将通过本机 DeepSeek Harness 发送下方脱敏信息，可能消耗服务额度。每份报告只提交一次。\n\n"+Summary(current),
                           "确认发送给 DeepSeek",MessageBoxButton.OKCancel,MessageBoxImage.Information,MessageBoxResult.Cancel)!=MessageBoxResult.OK) return;
        running=true;
        Get<Button>("Run").IsEnabled=Get<Button>("Explain").IsEnabled=Get<StackPanel>("History").IsEnabled=false;
        Note("DeepSeek 正在解读汇总数据…");
        try {
            var answer=await Task.Run(()=>Review(current));
            Note("DeepSeek 建议  ·  "+answer);
        } catch(Exception) {
            Note("未取得可用解读，请检查本机协作工具的任务记录。未自动重发，原预检结论仍然有效。");
        } finally {
            running=false;
            Get<Button>("Run").IsEnabled=Get<StackPanel>("History").IsEnabled=true;
        }
    }
    void Show(Report r, bool past) {
        current=r;
        bool saved=File.Exists(Saved(r));
        Get<Button>("Explain").IsEnabled=Linked() && !saved;
        Note(saved && new FileInfo(Saved(r)).Length<16384 ? "DeepSeek 建议  ·  "+File.ReadAllText(Saved(r)):"");
        int k=Array.IndexOf(States,r.verdict);
        Get<Border>("Hero").Background=Paint(Pale[k]);
        Text("Kicker",(past ? "历史记录  /  仅供回看":"本次结果  /  "+r.policy)+"    ·    "+When(r).ToString("MM-dd HH:mm:ss"));
        Text("Verdict",(past ? "历史预检":"本地预检")+Labels[k]);
        Text("Range",Short(r.@base)+"   →   "+Short(r.commit)+"    ·    "+r.changed+" 个文件变化");
        Text("Duration",r.seconds.ToString("0.0")+" 秒  /  4 项");
        Text("Advice",String.Join("\n",r.checks.OrderBy(x=>x.state=="pass").Select(x=>x.action).Concat(r.hints)
            .Where(x=>!String.IsNullOrEmpty(x)).Select(x=>"•  "+x).DefaultIfEmpty("请核对远端检查和项目验收记录。")));
        Get<Button>("Run").Content="重新预检   →";
        Get<Button>("Export").IsEnabled=true;
        Draw(r,-1);
    }
    Report InvokeEngine() {
        string wsl=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"wsl.exe");
        string args="-d "+target[0]+" --cd "+target[1]+" --exec /usr/bin/timeout -k 8s 600s "+
                    target[1]+"/.venv/bin/python -I -m aicoverage.gate --stream";
        var start=new ProcessStartInfo(wsl,args) {
            CreateNoWindow=true, UseShellExecute=false, RedirectStandardOutput=true,
            RedirectStandardError=true, StandardOutputEncoding=Encoding.UTF8 };
        using(var proc=Process.Start(start)) {
            proc.ErrorDataReceived += (s,e)=>{};
            proc.BeginErrorReadLine();
            string line;
            Report result=null;
            while ((line=proc.StandardOutput.ReadLine())!=null) {
                if (String.IsNullOrWhiteSpace(line)) continue;
                var message=json.Deserialize<Report>(line);
                if (message.error!=null) throw new InvalidOperationException(message.error);
                if (message.progress!=null) {
                    int index=Array.IndexOf(Keys,message.progress);
                    if(index<0) throw new InvalidDataException();
                    view.Dispatcher.Invoke(new Action(()=> {
                        Draw(null,index);
                        Text("Verdict","正在检查 · "+Titles[index]);
                        Text("Duration",(index+1)+" / 4");
                    }));
                } else { Validate(message); result=message; }
            }
            proc.WaitForExit();
            if(result==null || proc.ExitCode!=Array.IndexOf(States,result.verdict)) throw new InvalidDataException();
            return result;
        }
    }
    async Task Start() {
        if (running) return;
        running=true;
        Note("");
        Get<Button>("Explain").IsEnabled=Get<Button>("Run").IsEnabled=Get<Button>("Export").IsEnabled=false;
        Get<StackPanel>("History").IsEnabled=false;
        Get<Border>("Hero").Background=Paint("#DAE9FA");
        Text("Verdict","正在连接 WSL");
        Text("Kicker","本机执行  /  "+target[0]);
        Text("Range","本次独立执行，通常需要约一分钟");
        Text("Advice","检查期间请勿切换分支或编辑项目。结果与执行时的提交绑定。");
        Draw(null,-1);
        try {
            var r=await Task.Run(new Func<Report>(InvokeEngine));
            Show(r,false);
            try {
                Directory.CreateDirectory(cache);
                File.WriteAllText(Path.Combine(cache,r.run+".json"),json.Serialize(r),Encoding.UTF8);
                Recent();
            } catch(Exception) { Text("Advice",Get<TextBlock>("Advice").Text+"\n本机缓存不可写，请直接导出。"); }
        } catch(Exception ex) {
            current=null;
            Get<Border>("Hero").Background=Paint(Pale[2]);
            Text("Verdict","预检未完成");
            Text("Range",ex is InvalidOperationException ? ex.Message:"没有收到可核验的完整结果");
            Text("Advice","确认 WSL 发行版、项目路径及 .venv 可用，并检查当前分支包含 aicoverage.gate。恢复后重试。");
            Text("Duration","待重试"); Draw(null,-1);
        } finally {
            running=false; Get<Button>("Run").IsEnabled=Get<StackPanel>("History").IsEnabled=true;
        }
    }
    static string Markdown(Report r) {
        var s=new StringBuilder("# AI_Tese 本机预检 · "+Labels[Array.IndexOf(States,r.verdict)]+"\n\n");
        s.AppendLine("运行 "+r.run+"  \n时间 "+r.created+"  \n策略 "+r.policy+"  \n基线 "+r.@base+"  \n提交 "+r.commit+"  \n用时 "+r.seconds+" 秒\n");
        for(int i=0;i<4;i++) {
            var x=r.checks[i]; s.AppendLine("- "+Titles[i]+" · "+Labels[Array.IndexOf(States,x.state)]+" · "+x.detail+" "+x.action);
        }
        foreach(var hint in r.hints) s.AppendLine("- "+hint);
        s.AppendLine("\n工具版本  "+String.Join(" / ",r.tools.Select(p=>p.Key+" "+p.Value)));
        return s.AppendLine("\n仅表示该次本地预检。远端合并、容器、依赖与业务验收需单独核对。").ToString();
    }
    void Export() {
        if(current==null) return;
        var d=new SaveFileDialog {FileName="AI_Tese-"+Short(current.commit)+".md",Filter="Markdown 文件|*.md"};
        if(d.ShowDialog(window)==true) {
            try { File.WriteAllText(d.FileName,Markdown(current),Encoding.UTF8); }
            catch(Exception) { MessageBox.Show("无法写入所选位置，请检查权限。"); }
        }
    }
    void Snapshot(string file) {
        view.Measure(new Size(1070,790)); view.Arrange(new Rect(0,0,1070,790)); view.UpdateLayout();
        var image=new RenderTargetBitmap(1070,790,96,96,PixelFormats.Pbgra32);
        image.Render(view);
        var encoder=new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(image));
        using(var stream=File.Create(file)) encoder.Save(stream);
    }
    [STAThread] public static int Main(string[] args) {
        var app=new Application();
        var ui=new Studio();
        if(args.Length==1 && args[0]=="--verify") {
            var folder=AppDomain.CurrentDomain.BaseDirectory;
            app.Dispatcher.InvokeAsync(new Action(async delegate {
                try {
                    await ui.Start();
                    ui.Snapshot(Path.Combine(folder,"Studio-check.png"));
                    if(ui.current==null) { app.Shutdown(3); return; }
                    File.WriteAllText(Path.Combine(folder,"Studio-check.md"),Markdown(ui.current),Encoding.UTF8);
                    app.Shutdown(Array.IndexOf(States,ui.current.verdict));
                } catch(Exception ex) { File.WriteAllText(Path.Combine(folder,"check.log"),ex.ToString()); app.Shutdown(4); }
            }));
            return app.Run();
        }
        return app.Run(ui.window);
    }
}
