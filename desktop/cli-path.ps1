# Adds or removes one folder in the user's PATH. Used by cli-install.cjs and by the uninstaller.
param([Parameter(Mandatory)][ValidateSet('has', 'add', 'remove')][string]$Action, [Parameter(Mandatory)][string]$Folder)
$ErrorActionPreference = 'Stop'
$key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
# Unexpanded and with its own type: rewriting %VARIABLES% as today's values would break the user's other entries.
$value = [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
$kind = if ($key.GetValueNames() -contains 'Path') { $key.GetValueKind('Path') } else { [Microsoft.Win32.RegistryValueKind]::ExpandString }
$wanted = $Folder.TrimEnd('\')
$same = { [Environment]::ExpandEnvironmentVariables($_).Trim('"').TrimEnd('\') -eq $wanted }
$entries = @($value -split ';' | Where-Object { $_ })
$found = @($entries | Where-Object $same).Count -gt 0
if ($Action -eq 'has') { if ($found) { 'yes' } else { 'no' }; exit 0 }
if (($Action -eq 'add') -eq $found) { exit 0 }
$next = if ($Action -eq 'add') { $entries + $Folder } else { @($entries | Where-Object { -not (& $same) }) }
$key.SetValue('Path', ($next -join ';'), $kind)
# Removing a variable that does not exist changes nothing but tells running programs to read the environment again.
[Environment]::SetEnvironmentVariable('RIFT_FRAME_PATH_REFRESH', $null, 'User')
