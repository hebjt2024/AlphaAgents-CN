#Requires -Version 5.1
<#
.SYNOPSIS
    一键发布：版本号对齐 → 提交 → 推送 main → 打 tag → 推送 tag（触发 Docker 多架构发布）。

.DESCRIPTION
    docker.yml 发布门禁要求：tag vX.Y.Z 所指提交的 pyproject.toml version 必须等于 X.Y.Z，
    Dockerfile 内部还有第二道同样口径的校验。本脚本把整套发布顺序固化成一条命令：

      1. 校验：版本格式 / 目标版本大于当前版本 / 远端 tag 未被占用 /
         当前在 main 分支 / 已跟踪文件无未提交改动（未跟踪文件不影响）；
      2. 同步版本号到 pyproject.toml、uv.lock（本项目块）、Dockerfile、
         docker-compose.yml、webui/backend/server.py、.env.example，
         以及 docker.yml / scripts / docs 中的示例；
      3. 自检：pyproject / Dockerfile 版本一致，有 uv 时执行 uv lock --check --offline；
      4. 提交 `chore: 提升版本至 X.Y.Z` 并推送 main；
      5. 打 tag vX.Y.Z 并推送，触发 GitHub Actions 构建。

    若 pyproject 已经处于目标版本（例如版本提升已提交、只差打 tag），
    自动跳过 2/4，直接对当前 HEAD 打 tag。

.EXAMPLE
    # 常规发布（会先展示改动清单并要求确认）
    pwsh scripts/release.ps1 0.7.8

.EXAMPLE
    # 只看会改哪些文件，不做任何 git 操作（改动仍会写入工作区）
    pwsh scripts/release.ps1 0.7.8 -DryRun

.EXAMPLE
    # 免确认（CI / 熟练使用）
    pwsh scripts/release.ps1 0.7.8 -Yes
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Version,
    [switch]$DryRun,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

# ---------------------------------------------------------------------------
# 工具函数（统一用 .NET File IO，避免 PS5.1 默认编码破坏 UTF-8 中文）
# ---------------------------------------------------------------------------
function Read-Text([string]$Path) {
    return [System.IO.File]::ReadAllText($Path)
}

function Write-Text([string]$Path, [string]$Text) {
    [System.IO.File]::WriteAllText($Path, $Text, $Utf8NoBom)
}

function Read-ProjectVersion {
    $text = Read-Text 'pyproject.toml'
    $m = [regex]::Match($text, '(?m)^version\s*=\s*"([^"]+)"')
    if (-not $m.Success) { throw 'pyproject.toml 中找不到 version 字段' }
    return $m.Groups[1].Value
}

function Compare-VersionGreater([string]$Left, [string]$Right) {
    $l = $Left -split '\.' | ForEach-Object { [int]$_ }
    $r = $Right -split '\.' | ForEach-Object { [int]$_ }
    for ($i = 0; $i -lt 3; $i++) {
        if ($l[$i] -ne $r[$i]) { return $l[$i] -gt $r[$i] }
    }
    return $false
}

function Replace-Literal([string]$Path, [string]$Old, [string]$New, [int]$Expect = 1) {
    if (-not (Test-Path $Path)) { throw "文件不存在：$Path" }
    $text = Read-Text $Path
    $count = ([regex]::Matches($text, [regex]::Escape($Old))).Count
    if ($count -ne $Expect) {
        throw "$Path 中预期 $Expect 处、实际 $count 处「$Old」；请人工确认后重试"
    }
    Write-Text $Path $text.Replace($Old, $New)
    return $Path
}

function Replace-All([string]$Path, [string]$Old, [string]$New) {
    if (-not (Test-Path $Path)) { return $null }
    $text = Read-Text $Path
    $count = ([regex]::Matches($text, [regex]::Escape($Old))).Count
    if ($count -eq 0) { return $null }
    Write-Text $Path $text.Replace($Old, $New)
    return $Path
}

function Replace-UvLockVersion([string]$Old, [string]$New) {
    $text = Read-Text 'uv.lock'
    $pattern = '(name = "alphaagents-cn"\r?\nversion = ")' + [regex]::Escape($Old) + '(")'
    if (-not [regex]::IsMatch($text, $pattern)) {
        throw "uv.lock 中找不到 alphaagents-cn 的 version = `"$Old`" 块"
    }
    $text = [regex]::Replace($text, $pattern, ('${1}' + $New + '${2}'))
    Write-Text 'uv.lock' $text
    return 'uv.lock'
}

function Replace-HeaderVersion([string]$Path, [string]$Old, [string]$New) {
    # 只改 "> 适用版本" 行，避免误改历史变更记录
    if (-not (Test-Path $Path)) { return $null }
    $lines = [System.Collections.Generic.List[string]](Read-Text $Path) -split "`r?`n"
    $hit = 0
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^>\s*适用版本' -and $lines[$i].Contains($Old)) {
            $lines[$i] = $lines[$i].Replace($Old, $New)
            $hit++
        }
    }
    if ($hit -lt 1) { Write-Warning "$Path 未找到适用版本行（可忽略）"; return $null }
    Write-Text $Path ($lines -join "`n")
    return $Path
}

# ---------------------------------------------------------------------------
# 1. 入参与环境校验
# ---------------------------------------------------------------------------
$Version = $Version.Trim().TrimStart('v', 'V')
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "版本号格式应为 X.Y.Z，收到：$Version"
}
$tag = "v$Version"

$remoteTag = git ls-remote --tags origin "refs/tags/$tag"
if ($remoteTag) { throw "远端已存在 tag $tag（发布过的版本不可复用），请换一个新版本号" }

$branch = (git branch --show-current).Trim()
if ($branch -ne 'main') { throw "请在 main 分支执行（当前：$branch）" }

$dirty = git status --porcelain | Where-Object { ($_ -notmatch '^\?\?') -and ($_ -match '\S') }
if ($dirty) {
    throw "存在未提交的已跟踪改动：`n$($dirty -join "`n")`n请先提交或暂存（未跟踪文件不影响）"
}

$current = Read-ProjectVersion
$tagOnly = $false
if ($current -eq $Version) {
    $tagOnly = $true
    Write-Host "== pyproject 已是 $Version，跳过版本提升，直接对 HEAD 打 $tag ==" -ForegroundColor Yellow
}
else {
    if (-not (Compare-VersionGreater $Version $current)) {
        throw "目标版本 $Version 必须大于当前版本 $current（降级/重复请人工处理）"
    }
}

# ---------------------------------------------------------------------------
# 2. 版本号同步
# ---------------------------------------------------------------------------
$changed = New-Object System.Collections.Generic.List[string]
if (-not $tagOnly) {
    # 精确替换（各 1 处，多处即报错）
    $changed.Add((Replace-Literal 'pyproject.toml' "version = `"$current`"" "version = `"$Version`""))
    $changed.Add((Replace-UvLockVersion $current $Version))
    $changed.Add((Replace-Literal 'Dockerfile' "ARG APP_VERSION=$current" "ARG APP_VERSION=$Version"))
    $changed.Add((Replace-Literal 'docker-compose.yml' "APP_VERSION:-$current" "APP_VERSION:-$Version"))
    $changed.Add((Replace-Literal 'webui/backend/server.py' "os.getenv(`"APP_VERSION`", `"$current`")" "os.getenv(`"APP_VERSION`", `"$Version`")"))
    $changed.Add((Replace-Literal '.env.example' "APP_VERSION=$current" "APP_VERSION=$Version"))

    # 以下文件中的版本号只作示例，全局替换即可
    foreach ($path in @(
        '.github/workflows/docker.yml',
        'docs/DOCKER.md',
        'scripts/docker-build.sh', 'scripts/docker-build.ps1',
        'scripts/docker-push.sh', 'scripts/docker-push.ps1',
        'scripts/docker-deploy.sh', 'scripts/docker-deploy.ps1'
    )) {
        $hit = Replace-All $path $current $Version
        if ($hit) { $changed.Add($hit) }
    }
    $header = Replace-HeaderVersion 'docs/FEATURES_AND_API.md' $current $Version
    if ($header) { $changed.Add($header) }

    # 3. 自检
    if ((Read-ProjectVersion) -ne $Version) { throw "自检失败：pyproject 版本未更新为 $Version" }
    $dockerfileArg = [regex]::Match((Read-Text 'Dockerfile'), '(?m)^ARG APP_VERSION=(.+)$').Groups[1].Value
    if ($dockerfileArg -ne $Version) { throw "自检失败：Dockerfile APP_VERSION=$dockerfileArg" }
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv lock --check --offline
        if ($LASTEXITCODE -ne 0) { throw 'uv lock --check 未通过，uv.lock 与 pyproject 不一致' }
    }
    else {
        Write-Warning '未安装 uv，跳过 uv.lock 一致性检查（CI 会执行 uv sync --frozen）'
    }
}

# ---------------------------------------------------------------------------
# 4. 确认与执行
# ---------------------------------------------------------------------------
Write-Host ''
Write-Host "版本：$current → $Version（tag $tag）" -ForegroundColor Cyan
if ($changed.Count -gt 0) {
    Write-Host '将修改以下文件并提交：' -ForegroundColor Cyan
    $changed | ForEach-Object { Write-Host "  - $_" }
}
else {
    Write-Host '无文件改动（tag-only 模式）' -ForegroundColor Cyan
}
Write-Host "随后：push main → push $tag（触发 Docker 多架构发布）" -ForegroundColor Cyan
Write-Host ''

if ($DryRun) { Write-Host 'DryRun：未执行任何 git 操作' -ForegroundColor Yellow; return }
if (-not $Yes) {
    $answer = Read-Host '确认发布？(y/N)'
    if ($answer -notmatch '^[yY]') { Write-Host '已取消'; return }
}

if (-not $tagOnly) {
    git add -- $changed
    if ($LASTEXITCODE -ne 0) { throw 'git add 失败' }
    git commit -m "chore: 提升版本至 $Version"
    if ($LASTEXITCODE -ne 0) { throw 'git commit 失败' }
}
git push origin main
if ($LASTEXITCODE -ne 0) { throw 'git push origin main 失败' }

git tag $tag
if ($LASTEXITCODE -ne 0) { throw "git tag $tag 失败（若本地残留同名 tag，先执行 git tag -d $tag）" }
git push origin $tag
if ($LASTEXITCODE -ne 0) { throw "git push origin $tag 失败" }

Write-Host ''
Write-Host "发布已触发：https://github.com/hebjt2024/AlphaAgents-CN/actions" -ForegroundColor Green
Write-Host "镜像（构建完成后）：ghcr.io/hebjt2024/alphaagents-cn:$Version 与 :latest"
