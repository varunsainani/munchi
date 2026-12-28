# Puts small programs on a test computer that start like Word, PowerPoint and Excel: the same file names and places,
# a picture without a frame first, and then a window with a page of templates, or with an empty page if asked for one.
$code = @'
using System; using System.Drawing; using System.IO; using System.Windows.Forms;
class Office : ApplicationContext {
  static string app = "Word", page = "Document"; static int count = 0;
  static Form Window(bool empty) {
    var form = new Form { Text = empty ? page + (++count) + " - " + app : app, Width = 900, Height = 600, StartPosition = FormStartPosition.CenterScreen, KeyPreview = true };
    if (empty) form.Controls.Add(new TextBox { Multiline = true, Dock = DockStyle.Fill, Font = new Font("Segoe UI", 16) });
    else form.Controls.Add(new Label { Text = "Choose a template", Dock = DockStyle.Fill, Font = new Font("Segoe UI", 24) });
    form.KeyDown += (s, e) => { if (e.Control && e.KeyCode == Keys.N) Window(true).Show(); };
    form.FormClosed += (s, e) => { if (Application.OpenForms.Count == 0) Application.Exit(); };
    return form;
  }
  [STAThread] static void Main(string[] args) {
    var file = Path.GetFileNameWithoutExtension(Application.ExecutablePath).ToUpper();
    if (file == "POWERPNT") { app = "PowerPoint"; page = "Presentation"; }
    if (file == "EXCEL") { app = "Excel"; page = "Book"; }
    bool empty = args.Length > 0 && (args[0].ToLower() == "/w" || args[0].ToLower() == "/b");
    var picture = new Form { Text = app, FormBorderStyle = FormBorderStyle.None, Width = 420, Height = 260, StartPosition = FormStartPosition.CenterScreen, BackColor = Color.SteelBlue };
    var timer = new Timer { Interval = 2500 };
    timer.Tick += (s, e) => { timer.Stop(); Window(empty).Show(); picture.Close(); };
    timer.Start(); picture.Show(); Application.Run();
  }
}
'@
$place = "$env:ProgramFiles\Microsoft Office\root\Office16"
New-Item -ItemType Directory -Force $place | Out-Null
$shell = New-Object -ComObject WScript.Shell
foreach ($one in @(@("WINWORD", "Word"), @("POWERPNT", "PowerPoint"), @("EXCEL", "Excel"))) {
  Add-Type -TypeDefinition ($code -replace "class Office", "class Office$($one[0])") -ReferencedAssemblies System.Windows.Forms, System.Drawing -OutputAssembly "$place\$($one[0]).EXE" -OutputType WindowsApplication
  $link = $shell.CreateShortcut("$env:ProgramData\Microsoft\Windows\Start Menu\Programs\$($one[1]).lnk")
  $link.TargetPath = "$place\$($one[0]).EXE"; $link.Save()
}
Get-ChildItem $place | ForEach-Object { "$($_.Name) $($_.Length)" }
