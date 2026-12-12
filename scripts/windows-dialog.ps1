param([int]$ProcessId, [ValidateSet("file", "yes")] [string]$Action, [string]$FilePath)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$automation = [Windows.Automation.AutomationElement]
$condition = [Windows.Automation.PropertyCondition]
$tree = [Windows.Automation.TreeScope]
$findPid = $condition::new($automation::ProcessIdProperty, $ProcessId)
$dialogClass = $condition::new($automation::ClassNameProperty, "#32770")
$findDialog = [Windows.Automation.AndCondition]::new($findPid, $dialogClass)
$deadline = [DateTime]::UtcNow.AddSeconds(20)
do {
    $dialog = $automation::RootElement.FindFirst($tree::Children, $findDialog)
    if ($dialog) {
        if ($Action -eq "yes") {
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
            }
        }
        if ($button) {
            $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
            exit 0
        }
    }
    Start-Sleep -Milliseconds 250
} while ([DateTime]::UtcNow -lt $deadline)
throw "Windows UI Automation could not find the expected file or confirmation dialog."
