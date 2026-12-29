param(
    [Parameter(Mandatory=$true)][ValidatePattern('^/[A-Za-z0-9_./-]+$')][string]$Root,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_.-]*$')][string]$Distribution='Ubuntu',
    [string]$ReviewScript,
    [string]$OutputDirectory=(Join-Path $PSScriptRoot 'dist')
)
$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
$libs = @('WindowsBase','PresentationCore','PresentationFramework') | ForEach-Object {
    '/reference:' + (Join-Path $framework "WPF\$_.dll")
}
$null = New-Item -ItemType Directory -Force -Path $OutputDirectory
$out = Join-Path $OutputDirectory 'AI_Tese_Studio.exe'
$target = [IO.Path]::GetTempFileName()
try {
    $settings = @($Distribution,$Root)
    if ($ReviewScript) {
        $settings += (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
        $settings += (Resolve-Path -LiteralPath $ReviewScript).Path
    }
    [IO.File]::WriteAllLines($target, $settings, [Text.Encoding]::UTF8)
    & $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /nowarn:0649 $libs /reference:System.Xaml.dll /reference:System.Web.Extensions.dll "/out:$out" "/resource:$target,Target.txt" "/resource:$PSScriptRoot\Studio.xaml,Studio.xaml" "$PSScriptRoot\Studio.cs"
    if ($LASTEXITCODE -ne 0) { throw 'Desktop compilation failed' }
    Get-Item -LiteralPath $out | Select-Object FullName,Length
} finally {
    Remove-Item -LiteralPath $target -Force
}
