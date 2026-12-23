// Instalador do SeeYoo: so para a pessoa, sem pedir administrador.
//   /S  sem janela      /pasta=C:\...  onde      /sematalho  nada na area de trabalho
//   /atualizar /pid=N   chamado pelo proprio SeeYoo: espera ele fechar, troca e reabre
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;
using IOPath = System.IO.Path;

static class Installer
{
    public static string DefaultFolder()
    {
        using (var key = Registry.CurrentUser.OpenSubKey(Setup.UninstallKey))
        {
            var before = key == null ? null : key.GetValue("InstallLocation") as string;
            if (!string.IsNullOrEmpty(before) && Setup.IsInstalled(before)) return Setup.Clean(before);
        }
        return IOPath.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\SeeYoo");
    }

    public static void Check(string folder)
    {
        if (IOPath.GetPathRoot(folder).TrimEnd('\\') == folder.TrimEnd('\\'))
            throw new Problem("Escolha uma pasta, e não o disco inteiro.");
        if (File.Exists(folder)) throw new Problem("Já existe um arquivo com este nome.");
        if (Directory.Exists(folder) && !Setup.IsInstalled(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
            throw new Problem("Esta pasta já tem outras coisas dentro. Escolha uma vazia.");
    }

    public static void Run(string folder, bool desktop, Action<double, string> tell)
    {
        Check(folder);
        string fresh = IOPath.Combine(folder, ".novo"), old = IOPath.Combine(folder, ".velho");
        var existed = Setup.IsInstalled(folder);
        Directory.CreateDirectory(folder);
        // a marca vem antes: se algo parar no meio, da para tentar de novo na mesma pasta
        if (!existed) WriteMark(folder, "");
        Recover(folder, old);
        Setup.Delete(fresh);

        long total;
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("SeeYoo.zip"))
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
        {
            total = zip.Entries.Sum(e => e.Length);
            var drive = IOPath.GetPathRoot(folder);
            if (!drive.StartsWith(@"\\") && new DriveInfo(drive).AvailableFreeSpace < total + (100L << 20))
                throw new Problem("Falta espaço no disco. O SeeYoo precisa de " + (total / 1000000 + 100) + " MB livres.");
            try { Extract(zip, fresh, total, part => tell(part * 0.94, "Copiando os arquivos…")); }
            catch { try { Setup.Delete(fresh); } catch (Exception) { } throw; }
        }

        tell(0.95, "Trocando os arquivos…");
        if (Setup.IsRunning(folder)) throw new Problem("O SeeYoo foi aberto no meio. Feche e tente de novo.");
        Swap(folder, fresh, old);
        WriteMark(folder, Setup.Version);
        tell(0.98, "Criando os atalhos…");
        Shortcut.Create(Setup.StartMenuLink, folder);
        if (desktop) Shortcut.Create(Setup.DesktopLink, folder);
        Register(folder, total);
        // o que sobrar da versao antiga sai na proxima vez
        foreach (var left in new[] { fresh, old })
            try { Setup.Delete(left); } catch (Exception) { }
        tell(1, "Pronto");
    }

    static void WriteMark(string folder, string version)
    {
        File.WriteAllText(IOPath.Combine(folder, Setup.Mark),
            "Esta pasta foi criada pelo instalador do SeeYoo. Não guarde nada aqui.\r\nversao=" + version + "\r\n", Encoding.UTF8);
    }

    static void Extract(ZipArchive zip, string target, long total, Action<double> tell)
    {
        var root = target + "\\";
        var buffer = new byte[1 << 18];
        long done = 0;
        double told = 0;
        foreach (var entry in zip.Entries)
        {
            var path = IOPath.GetFullPath(IOPath.Combine(target, entry.FullName));
            if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new Problem("O instalador está estragado.");
            Directory.CreateDirectory(IOPath.GetDirectoryName(path));
            using (var from = entry.Open())
            using (var to = File.Create(path))
            {
                int got;
                while ((got = from.Read(buffer, 0, buffer.Length)) > 0)
                {
                    to.Write(buffer, 0, got);
                    done += got;
                    if ((double)done / total - told > 0.005) { told = (double)done / total; tell(told); }
                }
            }
        }
    }

    static void Swap(string folder, string fresh, string old)
    {
        Directory.CreateDirectory(old);
        var moved = new Stack<Tuple<string, string>>();  // para desfazer
        try
        {
            foreach (var name in Setup.Ours)
            {
                string now = IOPath.Combine(folder, name), kept = IOPath.Combine(old, name), next = IOPath.Combine(fresh, name);
                if (File.Exists(now) || Directory.Exists(now)) { Setup.Move(now, kept); moved.Push(Tuple.Create(kept, now)); }
                if (File.Exists(next) || Directory.Exists(next)) { Setup.Move(next, now); moved.Push(Tuple.Create(now, next)); }
            }
        }
        catch
        {
            foreach (var step in moved) Setup.Move(step.Item1, step.Item2);
            throw;
        }
    }

    // a luz caiu no meio de uma troca: devolve a versao antiga antes de comecar
    static void Recover(string folder, string old)
    {
        if (!Directory.Exists(old)) return;
        foreach (var name in Setup.Ours)
        {
            string kept = IOPath.Combine(old, name), now = IOPath.Combine(folder, name);
            if ((File.Exists(kept) || Directory.Exists(kept)) && !File.Exists(now) && !Directory.Exists(now)) Setup.Move(kept, now);
        }
        Setup.Delete(old);
    }

    static void Register(string folder, long size)
    {
        using (var key = Registry.CurrentUser.CreateSubKey(Setup.UninstallKey))
        {
            var remove = "\"" + IOPath.Combine(folder, "Desinstalar.exe") + "\"";
            key.SetValue("DisplayName", "SeeYoo");
            key.SetValue("DisplayVersion", Setup.Version);
            key.SetValue("Publisher", "SeeYoo (software livre)");
            key.SetValue("DisplayIcon", IOPath.Combine(folder, @"app\seeyoo\assets\icon.ico"));
            key.SetValue("InstallLocation", folder);
            key.SetValue("URLInfoAbout", "https://github.com/WEG0N/SeeYoo");
            key.SetValue("UninstallString", remove);
            key.SetValue("QuietUninstallString", remove + " /S");
            key.SetValue("EstimatedSize", (int)(size / 1024), RegistryValueKind.DWord);
            key.SetValue("NoModify", 1, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
    }
}

class InstallWindow : Card
{
    string folder;
    readonly bool updating;
    bool desktop = true;

    public InstallWindow(string folder, bool updating) : base(updating ? "Atualizar o SeeYoo" : "Instalar o SeeYoo", "Versão " + Setup.Version)
    {
        this.folder = folder;
        this.updating = updating;
        if (updating) WhenClosed(folder, Install); else Start();
    }

    void Start()
    {
        Page();
        var before = Setup.IsInstalled(folder) ? Setup.InstalledVersion(folder) : "";
        Say(before == "" ? "Suas câmeras no computador, direto pela rede de casa."
            : before == Setup.Version ? "Esta versão já está instalada. Dá para instalar de novo por cima."
            : "A versão " + before + " será trocada por esta.");
        Say(before == "" ? "Sem conta, sem nuvem e sem anúncios. Não precisa de administrador."
            : "Suas câmeras e configurações continuam como estão.", true, 6);

        var row = new DockPanel { Margin = new Thickness(0, 20, 0, 0) };
        var change = new Button { Content = "Mudar", Padding = new Thickness(14, 7, 14, 7), Margin = new Thickness(10, 0, 0, 0) };
        change.Click += delegate { Choose(); };
        DockPanel.SetDock(change, Dock.Right);
        row.Children.Add(change);
        row.Children.Add(new Border
        {
            Background = Paint("#151B20"), BorderBrush = Paint("#3A464F"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10), Padding = new Thickness(12, 8, 12, 8),
            Child = new TextBlock { Text = folder, ToolTip = folder, Foreground = Paint("#EEF2F4"), FontSize = 13, TextTrimming = TextTrimming.CharacterEllipsis, VerticalAlignment = VerticalAlignment.Center }
        });
        Body.Children.Add(row);
        var link = Ask("Criar atalho na área de trabalho", desktop);
        link.Click += delegate { desktop = link.IsChecked == true; };

        Push("Cancelar", false, Close);
        Push(before == "" ? "Instalar" : before == Setup.Version ? "Instalar de novo" : "Atualizar", true, delegate
        {
            try { Installer.Check(folder); }
            catch (Exception e) { Failed(Setup.Explain(e)); return; }
            WhenClosed(folder, Install);
        });
    }

    void Choose()
    {
        using (var dialog = new System.Windows.Forms.FolderBrowserDialog())
        {
            dialog.Description = "Onde instalar o SeeYoo";
            if (dialog.ShowDialog() != System.Windows.Forms.DialogResult.OK) return;
            var chosen = dialog.SelectedPath;
            if (!Setup.IsInstalled(chosen) && !IOPath.GetFileName(chosen).Equals("SeeYoo", StringComparison.OrdinalIgnoreCase))
                chosen = IOPath.Combine(chosen, "SeeYoo");
            folder = Setup.Clean(chosen);
        }
        Start();
    }

    void Install()
    {
        Page();
        Say(updating ? "Atualizando o SeeYoo" : "Instalando o SeeYoo");
        var status = Say("Preparando…", true, 6);
        Bar();
        Work(() => Installer.Run(folder, desktop && !updating, (part, text) =>
                Dispatcher.BeginInvoke(new Action(() => { status.Text = text; Fill(part); }))),
            Finished, Failed);
    }

    void Finished()
    {
        if (updating) { Open(); Close(); return; }
        Page();
        Say("Pronto, o SeeYoo está instalado.");
        Say("Na primeira vez, clique em “Adicionar câmera” e depois em “Procurar na rede”.", true, 6);
        var open = Ask("Abrir o SeeYoo agora", true, 20);
        Push("Concluir", true, delegate { if (open.IsChecked == true) Open(); Close(); });
    }

    void Failed(string error)
    {
        Page();
        Say(updating ? "A atualização não foi feita" : "O SeeYoo não foi instalado");
        Say(error, true, 8);
        if (updating) Say("A versão que você tinha continua no lugar.", true, 8);
        Push(updating ? "Abrir o SeeYoo" : "Fechar", false, delegate { if (updating) Open(); Close(); });
        Push("Tentar de novo", true, delegate { if (updating) WhenClosed(folder, Install); else Start(); });
    }

    void Open()
    {
        try { Process.Start(Setup.AppStart(folder)); }
        catch (System.ComponentModel.Win32Exception) { }
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        string folder;
        try { folder = Setup.Clean(Setup.Option(args, "pasta") ?? Installer.DefaultFolder()); }
        catch (Exception) { return 1; }
        var updating = Setup.Has(args, "atualizar") && Setup.IsInstalled(folder);
        if (updating) Setup.WaitExit(Setup.Option(args, "pid"), 40);
        if (Setup.Has(args, "S"))
        {
            if (Setup.IsRunning(folder)) return 2;
            try { Installer.Run(folder, !updating && !Setup.Has(args, "sematalho"), (part, text) => { }); return 0; }
            catch (Exception e)
            {
                File.WriteAllText(IOPath.Combine(IOPath.GetTempPath(), "SeeYoo-Instalador.log"), Setup.Explain(e) + "\r\n" + e);
                return 1;
            }
        }
        new Application().Run(new InstallWindow(folder, updating));
        return 0;
    }
}
