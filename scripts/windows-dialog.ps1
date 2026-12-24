param([int]$ProcessId, [ValidateSet("file", "yes")] [string]$Action, [string]$FilePath,
      [string]$Title)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms
$automation = [Windows.Automation.AutomationElement]
$condition = [Windows.Automation.PropertyCondition]
$tree = [Windows.Automation.TreeScope]
$findPid = $condition::new($automation::ProcessIdProperty, $ProcessId)

function Submit-FileName($dialog, [string]$path) {
    # Recent Windows dialogs sometimes omit the legacy filename and Save IDs
    # from the UI Automation tree. Only send input to the owning test dialog.
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class VeilTestDialog {
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", SetLastError = true)]
    static extern uint SendInput(uint count, Input[] inputs, int size);
    [StructLayout(LayoutKind.Sequential)] struct Input { public uint type; public Data data; }
    [StructLayout(LayoutKind.Explicit)] struct Data {
        [FieldOffset(0)] public Key key;
        [FieldOffset(0)] public Mouse mouse;
    }
    [StructLayout(LayoutKind.Sequential)] struct Key {
        public ushort virtualKey, scan;
        public uint flags, time;
        public UIntPtr extra;
    }
    [StructLayout(LayoutKind.Sequential)] struct Mouse {
        public int x, y;
        public uint data, flags, time;
        public UIntPtr extra;
    }
    public static bool TypeUnicode(string text) {
        var events = new Input[text.Length * 2];
        for (int i = 0; i < text.Length; i++) {
            events[i * 2] = new Input { type = 1, data = new Data {
                key = new Key { scan = text[i], flags = 4 }
            }};
            events[i * 2 + 1] = new Input { type = 1, data = new Data {
                key = new Key { scan = text[i], flags = 6 }
            }};
        }
        return SendInput((uint)events.Length, events, Marshal.SizeOf(typeof(Input))) == events.Length;
    }
}
'@
    $handle = [IntPtr]$dialog.Current.NativeWindowHandle
    if ([VeilTestDialog]::GetForegroundWindow() -ne $handle) {
        $shell = New-Object -ComObject WScript.Shell
        [void]$shell.AppActivate($ProcessId)
        [void][VeilTestDialog]::SetForegroundWindow($handle)
    }
    if ([VeilTestDialog]::GetForegroundWindow() -ne $handle) {
        throw 'Could not focus the Windows file dialog owned by Veil.'
    }
    [Windows.Forms.SendKeys]::SendWait('%n')
    [Windows.Forms.SendKeys]::SendWait('^a')
    if (![VeilTestDialog]::TypeUnicode($path)) {
        throw 'Could not enter the Unicode fixture path.'
    }
    [Windows.Forms.SendKeys]::SendWait('{ENTER}')
}

$deadline = [DateTime]::UtcNow.AddSeconds(20)
do {
    foreach ($dialog in $automation::RootElement.FindAll($tree::Children, $findPid)) {
      try {
        $window = $dialog.Current
        if ($window.ClassName -ne '#32770' -or ($Title -and $window.Name -ne $Title)) { continue }
        $isFileDialog = $window.Name -match '^(Open|Open document|Save As|Ouvrir un document|Enregistrer sous)$'
        if ($Action -eq "yes") {
            if ($isFileDialog) { continue }
            $button = $dialog.FindFirst($tree::Descendants, $condition::new($automation::AutomationIdProperty, "6"))
        } else {
            $button = $null
            $field = $dialog.FindFirst($tree::Descendants, $condition::new($automation::AutomationIdProperty, "1148"))
            if ($field) {
                $edit = $field.FindFirst($tree::Descendants, $condition::new(
                    $automation::ControlTypeProperty, [Windows.Automation.ControlType]::Edit))
                if (!$edit -and $field.Current.ControlType -eq [Windows.Automation.ControlType]::Edit) {
                    $edit = $field
                }
                $button = $dialog.FindFirst($tree::Descendants, $condition::new($automation::AutomationIdProperty, "1"))
                if (!$field -or !$edit -or !$button) { $button = $null }
            }
            if ($button) {
                $edit.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).SetValue($FilePath)
            } elseif ($isFileDialog) {
                Submit-FileName $dialog $FilePath
                exit 0
            }
        }
        if ($button) {
            $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
            exit 0
        }
      } catch {
        if ($_.Exception.InnerException -isnot [Windows.Automation.ElementNotAvailableException]) { throw }
      }
    }
    Start-Sleep -Milliseconds 250
} while ([DateTime]::UtcNow -lt $deadline)
throw "Windows UI Automation could not find the expected file or confirmation dialog."
