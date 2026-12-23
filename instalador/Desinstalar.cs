// Desinstalador do SeeYoo. Videos e fotos nunca sao apagados.
//   /S  sem janela, guardando cameras e configuracoes
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;
using IOPath = System.IO.Path;

static class Remover
{
    public static void Run(string folder, bool data, Action<double, string> tell)
    {
        if (!Setup.IsInstalled(folder)) throw new Problem("O SeeYoo não está mais nesta pasta.");
        if (Setup.IsRunning(folder)) throw new Problem("O SeeYoo está aberto. Feche e tente de novo.");
        tell(0.1, "Apagando os arquivos…");
        var names = Setup.Ours.Concat(new[] { ".novo", ".velho" }).ToArray();
        for (var i = 0; i < names.Length; i++)
        {
            Setup.Delete(IOPath.Combine(folder, names[i]));
            tell(0.1 + 0.7 * (i + 1) / names.Length, "Apagando os arquivos…");
        }
        tell(0.85, "Tirando os atalhos…");
        foreach (var link in new[] { Setup.StartMenuLink, Setup.DesktopLink })
            if (Shortcut.PointsTo(link, folder)) Setup.Delete(link);
        Unregister(folder);
        if (data) DeleteData(IOPath.Combine(Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData), "SeeYoo"), "SeeYoo");
        // a marca sai por ultimo; se a pessoa guardou algo aqui, a pasta fica
        Setup.Delete(IOPath.Combine(folder, Setup.Mark));
        if (!Directory.EnumerateFileSystemEntries(folder).Any())
            try { Setup.Retry(() => Directory.Delete(folder)); } catch (IOException) { }
        tell(1, "Pronto");
    }

    static void Unregister(string folder)
    {
        // o registro pode ser de outra copia, instalada em outra pasta
        string where;
        using (var key = Registry.CurrentUser.OpenSubKey(Setup.UninstallKey))
            where = key == null ? null : key.GetValue("InstallLocation") as string;
        if (where != null && Setup.Clean(where).Equals(folder, StringComparison.OrdinalIgnoreCase))
            Registry.CurrentUser.DeleteSubKeyTree(Setup.UninstallKey, false);
        using (var key = Registry.CurrentUser.OpenSubKey(Setup.RunKey, true))
        {
            var command = key == null ? null : key.GetValue(Setup.Name) as string;
            if (command == null || command.IndexOf(folder + "\\", StringComparison.OrdinalIgnoreCase) < 0) return;
            key.DeleteValue(Setup.Name, false);
        }
        using (var key = Registry.CurrentUser.OpenSubKey(Setup.ApprovedKey, true))
            if (key != null) key.DeleteValue(Setup.Name, false);
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Credential
    {
        public int Flags, Type;
        public string Target, Comment;
        public long Written;
        public int Size;
        public IntPtr Blob;
        public int Persist, Attributes;
        public IntPtr AttributeList;
        public string Alias, User;
    }

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CredEnumerate(string filter, int flags, out int count, out IntPtr list);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CredDelete(string target, int type, int flags);
    [DllImport("advapi32.dll")]
    static extern void CredFree(IntPtr list);

    static void DeleteData(string folder, string service)
    {
        Setup.Delete(folder);
        int count;
        IntPtr list;
        if (!CredEnumerate(null, 0, out count, out list)) return;
        var names = new List<string>();
        for (var i = 0; i < count; i++)
        {
            var one = (Credential)Marshal.PtrToStructure(Marshal.ReadIntPtr(list, i * IntPtr.Size), typeof(Credential));
            // o cofre guarda como "SeeYoo" ou "nome@SeeYoo"
            if (one.Type == 1 && one.Target != null && (one.Target == service || one.Target.EndsWith("@" + service))) names.Add(one.Target);
        }
        CredFree(list);
        foreach (var name in names) CredDelete(name, 1, 0);
    }
}

class RemoveWindow : Card
{
    readonly string folder;
    bool data;

    public RemoveWindow(string folder) : base("Desinstalar o SeeYoo", "Versão " + Setup.Version)
    {
        this.folder = folder;
        Start();
    }

    void Start()
    {
        Page();
        Say("Tirar o SeeYoo deste computador?");
        Say("Os vídeos e as fotos que você gravou não são apagados.", true, 6);
        var box = Ask("Apagar também minhas câmeras, senhas e configurações", data, 20);
        box.Click += delegate { data = box.IsChecked == true; };
        Push("Cancelar", false, Close);
        Push("Desinstalar", true, delegate { WhenClosed(folder, Remove); });
    }

    void Remove()
    {
        Page();
        Say("Desinstalando o SeeYoo");
        var status = Say("Preparando…", true, 6);
        Bar();
        Work(() => Remover.Run(folder, data, (part, text) =>
            Dispatcher.BeginInvoke(new Action(() => { status.Text = text; Fill(part); }))),
            delegate
            {
                Page();
                Say("O SeeYoo foi desinstalado.");
                Say(data ? "Os vídeos e as fotos continuam nas suas pastas." : "As câmeras e configurações ficaram guardadas, caso você instale de novo.", true, 6);
                Push("Fechar", true, Close);
            },
            delegate(string error)
            {
                Page();
                Say("O SeeYoo não foi desinstalado por completo");
                Say(error, true, 8);
                Push("Fechar", false, Close);
                Push("Tentar de novo", true, Start);
            });
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        var me = Assembly.GetExecutingAssembly().Location;
        var folder = Setup.Option(args, "pasta");
        if (folder == null)
        {
            // roda de uma copia: o Windows nao deixa um programa apagar a si mesmo
            var temp = IOPath.Combine(IOPath.GetTempPath(), "SeeYoo-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Directory.CreateDirectory(temp);
            var copy = IOPath.Combine(temp, "Desinstalar.exe");
            File.Copy(me, copy);
            var start = new ProcessStartInfo(copy, "\"/pasta=" + IOPath.GetDirectoryName(me) + "\"" + (Setup.Has(args, "S") ? " /S" : ""))
            { UseShellExecute = false, WorkingDirectory = temp };
            Process.Start(start).Dispose();
            return 0;
        }
        folder = Setup.Clean(folder);
        if (Setup.Has(args, "S"))
        {
            try { Remover.Run(folder, false, (part, text) => { }); return 0; }
            catch (Exception) { return 1; }
        }
        new Application().Run(new RemoveWindow(folder));
        return 0;
    }
}
