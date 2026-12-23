// Partes usadas pelo instalador e pelo desinstalador do SeeYoo. C# 5, .NET Framework 4.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using Microsoft.Win32;
using IOPath = System.IO.Path;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

class Problem : Exception { public Problem(string text) : base(text) { } }

static class Setup
{
    public const string Name = "SeeYoo", Mark = "instalado.txt";
    public const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\SeeYoo";
    public const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    public const string ApprovedKey = @"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run";
    // so estes nomes sao trocados ou apagados; o resto da pasta nao e nosso
    public static readonly string[] Ours = { "python", "app", "LICENSE.txt", "NOTICE.md", "Desinstalar.exe" };

    public static string Version
    {
        get { return Assembly.GetExecutingAssembly().GetName().Version.ToString(3); }
    }

    public static string Option(string[] args, string name)
    {
        var found = args.FirstOrDefault(a => a.StartsWith("/" + name + "=", StringComparison.OrdinalIgnoreCase));
        return found == null ? null : found.Substring(name.Length + 2).Trim('"');
    }

    public static bool Has(string[] args, string name)
    {
        return args.Any(a => a.Equals("/" + name, StringComparison.OrdinalIgnoreCase));
    }

    public static string Clean(string folder)
    {
        return IOPath.GetFullPath(folder).TrimEnd('\\');
    }

    public static bool IsInstalled(string folder)
    {
        return File.Exists(IOPath.Combine(folder, Mark));
    }

    public static string InstalledVersion(string folder)
    {
        try
        {
            var line = File.ReadAllLines(IOPath.Combine(folder, Mark)).FirstOrDefault(l => l.StartsWith("versao="));
            return line == null ? "" : line.Substring(7).Trim();
        }
        catch (IOException) { return ""; }
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern IntPtr OpenProcess(int access, bool inherit, int pid);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern bool QueryFullProcessImageName(IntPtr handle, int flags, StringBuilder name, ref int size);

    // o SeeYoo desta pasta esta aberto?
    public static bool IsRunning(string folder)
    {
        var start = IOPath.Combine(Clean(folder), "python") + "\\";
        foreach (var process in Process.GetProcesses())
        {
            using (process)
            {
                var handle = OpenProcess(0x1000, false, process.Id);
                if (handle == IntPtr.Zero) continue;
                var name = new StringBuilder(1024);
                var size = name.Capacity;
                var fine = QueryFullProcessImageName(handle, 0, name, ref size);
                CloseHandle(handle);
                if (fine && name.ToString().StartsWith(start, StringComparison.OrdinalIgnoreCase)) return true;
            }
        }
        return false;
    }

    public static void WaitExit(string pid, int seconds)
    {
        int id;
        if (!int.TryParse(pid, out id)) return;
        try { using (var process = Process.GetProcessById(id)) process.WaitForExit(seconds * 1000); }
        catch (ArgumentException) { }
        catch (InvalidOperationException) { }
    }

    // antivirus e indexador seguram arquivos por instantes: insiste um pouco
    public static void Retry(Action action)
    {
        for (var turn = 0; ; turn++)
        {
            try { action(); return; }
            catch (Exception e)
            {
                if (!(e is IOException || e is UnauthorizedAccessException) || turn >= 20) throw;
                Thread.Sleep(250);
            }
        }
    }

    public static void Move(string from, string to)
    {
        Retry(() => { if (Directory.Exists(from)) Directory.Move(from, to); else File.Move(from, to); });
    }

    public static void Delete(string path)
    {
        Retry(() =>
        {
            if (Directory.Exists(path)) Directory.Delete(path, true);
            else if (File.Exists(path)) { File.SetAttributes(path, FileAttributes.Normal); File.Delete(path); }
        });
    }

    public static string Explain(Exception e)
    {
        if (e is Problem) return e.Message;
        if (e is UnauthorizedAccessException)
            return "O Windows não deixou mexer nesta pasta. Escolha outra ou confira o antivírus.";
        var code = Marshal.GetHRForException(e) & 0xFFFF;
        if (code == 112 || code == 39) return "O disco encheu.";
        // pasta com um arquivo aberto responde "acesso negado"
        if (code == 5 || code == 32 || code == 33) return "Um arquivo está sendo usado por outro programa. Feche o SeeYoo e tente de novo.";
        return "Não deu certo: " + e.Message;
    }

    public static string StartMenuLink
    {
        get { return IOPath.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "SeeYoo.lnk"); }
    }
    public static string DesktopLink
    {
        get { return IOPath.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "SeeYoo.lnk"); }
    }

    public static ProcessStartInfo AppStart(string folder)
    {
        return new ProcessStartInfo(IOPath.Combine(folder, @"python\pythonw.exe"),
            "\"" + IOPath.Combine(folder, @"app\main.py") + "\"") { WorkingDirectory = folder, UseShellExecute = false };
    }
}

// ------------------------------------------------------------------ atalhos

[ComImport, Guid("00021401-0000-0000-C000-000000000046")]
class ShellLink { }

[ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
interface IShellLinkW
{
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int max, IntPtr data, int flags);
    void GetIDList(out IntPtr list);
    void SetIDList(IntPtr list);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder text, int max);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string text);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder dir, int max);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string dir);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder args, int max);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string args);
    void GetHotkey(out short key);
    void SetHotkey(short key);
    void GetShowCmd(out int show);
    void SetShowCmd(int show);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder path, int max, out int index);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string path, int index);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string path, int reserved);
    void Resolve(IntPtr window, int flags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
struct PropertyKey { public Guid Format; public int Id; }

[StructLayout(LayoutKind.Sequential)]
struct PropVariant { public short Type; public short A, B, C; public IntPtr Value; public IntPtr More; }

[ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
interface IPropertyStore
{
    void GetCount(out int count);
    void GetAt(int index, out PropertyKey key);
    void GetValue(ref PropertyKey key, out PropVariant value);
    void SetValue(ref PropertyKey key, ref PropVariant value);
    void Commit();
}

static class Shortcut
{
    public static void Create(string link, string folder)
    {
        var start = Setup.AppStart(folder);
        var shell = (IShellLinkW)new ShellLink();
        shell.SetPath(start.FileName);
        shell.SetArguments(start.Arguments);
        shell.SetWorkingDirectory(folder);
        shell.SetDescription("Suas câmeras, direto pela rede de casa");
        shell.SetIconLocation(IOPath.Combine(folder, @"app\seeyoo\assets\icon.ico"), 0);
        // o mesmo nome que o app usa: a barra de tarefas junta janela, icone e avisos
        var key = new PropertyKey { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Id = 5 };
        var value = new PropVariant { Type = 31, Value = Marshal.StringToCoTaskMemUni("SeeYoo") };
        try
        {
            ((IPropertyStore)shell).SetValue(ref key, ref value);
            ((IPropertyStore)shell).Commit();
        }
        finally { Marshal.FreeCoTaskMem(value.Value); }
        ((IPersistFile)shell).Save(link, true);
        Marshal.ReleaseComObject(shell);
    }

    // o atalho pode ser de outra copia do SeeYoo
    public static bool PointsTo(string link, string folder)
    {
        if (!File.Exists(link)) return false;
        try
        {
            var shell = (IShellLinkW)new ShellLink();
            ((IPersistFile)shell).Load(link, 0);
            var path = new StringBuilder(1024);
            shell.GetPath(path, path.Capacity, IntPtr.Zero, 4);
            Marshal.ReleaseComObject(shell);
            return path.ToString().StartsWith(Setup.Clean(folder) + "\\", StringComparison.OrdinalIgnoreCase);
        }
        catch (COMException) { return false; }
    }
}

// ------------------------------------------------------------------- janela

class Card : Window
{
    const string Styles = @"
<ResourceDictionary xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
                    xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>
  <Style TargetType='Button'>
    <Setter Property='Foreground' Value='#EEF2F4'/><Setter Property='Background' Value='#2A333A'/>
    <Setter Property='FontSize' Value='14'/><Setter Property='FontWeight' Value='Medium'/>
    <Setter Property='Padding' Value='20,10'/><Setter Property='Cursor' Value='Hand'/>
    <Setter Property='FocusVisualStyle' Value='{x:Null}'/>
    <Setter Property='Template'><Setter.Value>
      <ControlTemplate TargetType='Button'>
        <Border x:Name='b' CornerRadius='10' Background='{TemplateBinding Background}' Padding='{TemplateBinding Padding}'
                BorderThickness='2' BorderBrush='Transparent'>
          <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
        </Border>
        <ControlTemplate.Triggers>
          <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='b' Property='Opacity' Value='0.86'/></Trigger>
          <Trigger Property='IsPressed' Value='True'><Setter TargetName='b' Property='Opacity' Value='0.7'/></Trigger>
          <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='b' Property='BorderBrush' Value='#EEF2F4'/></Trigger>
          <Trigger Property='IsEnabled' Value='False'><Setter TargetName='b' Property='Opacity' Value='0.45'/></Trigger>
        </ControlTemplate.Triggers>
      </ControlTemplate>
    </Setter.Value></Setter>
  </Style>
  <Style TargetType='CheckBox'>
    <Setter Property='Foreground' Value='#EEF2F4'/><Setter Property='FontSize' Value='14'/>
    <Setter Property='Cursor' Value='Hand'/><Setter Property='FocusVisualStyle' Value='{x:Null}'/>
    <Setter Property='Template'><Setter.Value>
      <ControlTemplate TargetType='CheckBox'>
        <Grid Background='Transparent'>
          <Grid.ColumnDefinitions><ColumnDefinition Width='Auto'/><ColumnDefinition/></Grid.ColumnDefinitions>
          <Border x:Name='box' Width='20' Height='20' CornerRadius='5' Background='#151B20' BorderBrush='#3A464F'
                  BorderThickness='1' VerticalAlignment='Top'>
            <Path x:Name='tick' Data='M4,9 L8,13 L15,5' Stroke='#04342C' StrokeThickness='2' Visibility='Collapsed'/>
          </Border>
          <ContentPresenter Grid.Column='1' Margin='10,0,0,0' VerticalAlignment='Center'/>
        </Grid>
        <ControlTemplate.Triggers>
          <Trigger Property='IsChecked' Value='True'>
            <Setter TargetName='box' Property='Background' Value='#5DCAA5'/>
            <Setter TargetName='box' Property='BorderBrush' Value='#5DCAA5'/>
            <Setter TargetName='tick' Property='Visibility' Value='Visible'/>
          </Trigger>
          <Trigger Property='IsKeyboardFocused' Value='True'>
            <Setter TargetName='box' Property='BorderBrush' Value='#EEF2F4'/>
            <Setter TargetName='box' Property='BorderThickness' Value='2'/>
          </Trigger>
        </ControlTemplate.Triggers>
      </ControlTemplate>
    </Setter.Value></Setter>
  </Style>
</ResourceDictionary>";

    protected readonly StackPanel Body = new StackPanel();
    protected readonly StackPanel Buttons = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
    protected bool Busy;  // no meio da troca de arquivos a janela nao fecha
    FrameworkElement bar;

    public static Brush Paint(string color)
    {
        return (Brush)new BrushConverter().ConvertFromString(color);
    }

    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr window, int what, ref int value, int size);

    public Card(string title, string under)
    {
        Title = title;
        Width = 540;
        SizeToContent = SizeToContent.Height;
        ResizeMode = ResizeMode.CanMinimize;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = Paint("#101418");
        FontFamily = new FontFamily("Segoe UI Variable Text, Segoe UI");
        UseLayoutRounding = true;
        Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Parse(Styles));

        var head = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 0, 0, 24) };
        var logo = Logo(56);
        head.Children.Add(logo);
        var names = new StackPanel { Margin = new Thickness(16, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        names.Children.Add(new TextBlock { Text = "SeeYoo", FontSize = 26, FontWeight = FontWeights.SemiBold, Foreground = Paint("#EEF2F4") });
        names.Children.Add(new TextBlock { Text = under, FontSize = 13, Foreground = Paint("#A9B5BC") });
        head.Children.Add(names);

        var all = new StackPanel { Margin = new Thickness(32, 28, 32, 28) };
        all.Children.Add(head);
        Body.MinHeight = 132;
        all.Children.Add(Body);
        Buttons.Margin = new Thickness(0, 24, 0, 0);
        Buttons.MinHeight = 44;  // a janela nao muda de altura entre as telas
        all.Children.Add(Buttons);
        Content = all;

        SourceInitialized += delegate
        {
            var window = new WindowInteropHelper(this).Handle;
            int dark = 1, color = 0x181410;  // 0x00BBGGRR
            DwmSetWindowAttribute(window, 20, ref dark, 4);
            DwmSetWindowAttribute(window, 35, ref color, 4);
        };
        Closing += (s, e) => { if (Busy) e.Cancel = true; };
    }

    static FrameworkElement Logo(double size)
    {
        var art = new Canvas { Width = 256, Height = 256 };
        Action<double, double, double, double, double, string> add = (x, y, w, h, round, color) =>
        {
            var shape = new Rectangle { Width = w, Height = h, RadiusX = round, RadiusY = round, Fill = Paint(color) };
            Canvas.SetLeft(shape, x);
            Canvas.SetTop(shape, y);
            art.Children.Add(shape);
        };
        add(8, 8, 240, 240, 56, "#5DCAA5");
        add(32, 82, 92, 92, 46, "#04342C");
        add(132, 82, 92, 92, 46, "#04342C");
        add(71, 97, 38, 38, 19, "#EEF2F4");
        add(171, 97, 38, 38, 19, "#EEF2F4");
        return new Viewbox { Width = size, Height = size, Child = art };
    }

    protected void Page()
    {
        Body.Children.Clear();
        Buttons.Children.Clear();
        bar = null;
    }

    protected TextBlock Say(string text, bool soft = false, double top = 0)
    {
        var block = new TextBlock
        {
            Text = text, TextWrapping = TextWrapping.Wrap, FontSize = soft ? 13 : 15,
            Foreground = Paint(soft ? "#A9B5BC" : "#EEF2F4"), Margin = new Thickness(0, top, 0, 0)
        };
        Body.Children.Add(block);
        return block;
    }

    protected CheckBox Ask(string text, bool on, double top = 16)
    {
        var label = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap };
        var box = new CheckBox { Content = label, IsChecked = on, Margin = new Thickness(0, top, 0, 0) };
        System.Windows.Automation.AutomationProperties.SetName(box, text);
        Body.Children.Add(box);
        return box;
    }

    protected Button Push(string text, bool main, Action action)
    {
        var button = new Button { Content = text, Margin = new Thickness(10, 0, 0, 0), IsDefault = main, IsCancel = !main };
        if (main) { button.Background = Paint("#5DCAA5"); button.Foreground = Paint("#04342C"); }
        button.Click += delegate { action(); };
        Buttons.Children.Add(button);
        if (main) button.Loaded += delegate { button.Focus(); };
        return button;
    }

    protected void Bar()
    {
        var track = new Border { Height = 8, CornerRadius = new CornerRadius(4), Background = Paint("#2A333A"), Margin = new Thickness(0, 18, 0, 0) };
        bar = new Border { Height = 8, CornerRadius = new CornerRadius(4), Background = Paint("#5DCAA5"), HorizontalAlignment = HorizontalAlignment.Left, Width = 0 };
        track.Child = (Border)bar;
        Body.Children.Add(track);
    }

    protected void Fill(double part)
    {
        if (bar != null) bar.Width = Math.Max(0, Math.Min(1, part)) * ((FrameworkElement)bar.Parent).ActualWidth;
    }

    // espera a pessoa fechar o SeeYoo e segue sozinho
    protected void WhenClosed(string folder, Action go)
    {
        if (!Setup.IsRunning(folder)) { go(); return; }
        Page();
        Say("O SeeYoo está aberto. Feche para continuar.");
        Say("Clique com o botão direito no ícone dele, perto do relógio, e escolha “Sair e parar de gravar”. " +
            "Isto segue sozinho quando ele fechar.", true, 8);
        Push("Cancelar", false, Close);
        var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        timer.Tick += delegate { if (!Setup.IsRunning(folder)) { timer.Stop(); go(); } };
        Closed += delegate { timer.Stop(); };
        timer.Start();
    }

    // trabalho fora da tela; a resposta volta para ela
    protected void Work(Action work, Action done, Action<string> failed)
    {
        Busy = true;
        var thread = new Thread(() =>
        {
            string error = null;
            try { work(); }
            catch (Exception e) { error = Setup.Explain(e); }
            Dispatcher.BeginInvoke(new Action(() => { Busy = false; if (error == null) done(); else failed(error); }));
        });
        thread.SetApartmentState(ApartmentState.STA);  // os atalhos usam COM
        thread.IsBackground = true;
        thread.Start();
    }
}
