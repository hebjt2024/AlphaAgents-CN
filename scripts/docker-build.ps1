#Requires -Version 5.1
<#
.SYNOPSIS
    构建 AlphaAgents-CN Docker 镜像（可选多架构 / 推送）。

.DESCRIPTION
    - 本地构建默认使用 pyproject.toml 版本；推送必须显式指定与 pyproject.toml 一致的新版本标签。
    - 若标签已发布且当前跟踪文件与该 tag 不同，脚本会拒绝覆盖。
    - 同时打 <version> 与 latest 两个标签。
    - 自动注入 OCI 标签（版本 / Git 提交 / 构建时间），便于溯源。
    - 多架构构建必须配合 -Push（Docker 无法把多架构镜像 load 到本地）。

.EXAMPLE
    # 本地单架构构建，产出 alphaagents-cn:0.7.8 与 :latest
    pwsh scripts/docker-build.ps1

.EXAMPLE
    # 发布前已将 pyproject.toml 更新到 0.7.8；国内网络加速 + 指定版本
    pwsh scripts/docker-build.ps1 -Tag 0.7.8 -PipIndexUrl https://pypi.tuna.tsinghua.edu.cn/simple

.EXAMPLE
    # 发布前已把 pyproject.toml 更新到 0.7.8；多架构构建并推送
    pwsh scripts/docker-build.ps1 -Tag 0.7.8 -Registry ghcr.io/your-name -Platforms linux/amd64,linux/arm64 -Push

.EXAMPLE
    # 发布前已把 pyproject.toml 更新到 0.7.8；推到阿里云 ACR（需先 docker login）
    pwsh scripts/docker-build.ps1 -Tag 0.7.8 -Registry registry.cn-hangzhou.aliyuncs.com/your-ns -Push

.EXAMPLE
    # 网络受限：换国内 apt/pip 源
    pwsh scripts/docker-build.ps1 -AptMirror mirrors.aliyun.com `
        -PipIndexUrl https://mirrors.aliyun.com/pypi/simple/

.EXAMPLE
    # 网络受限：走本机代理（会自动转换为 host.docker.internal）
    pwsh scripts/docker-build.ps1 -Proxy http://127.0.0.1:7890
#>
[CmdletBinding()]
param(
    [string]$Tag = "",
    [string]$Registry = "",
    [string]$ImageName = "alphaagents-cn",
    [string]$Platforms = "",
    [string]$PipIndexUrl = "",
    [string]$AptMirror = "",
    [string]$Proxy = "",
    [string]$Builder = "alphaagents-builder",
    [switch]$Push,
    [switch]$NoCache
)

$ErrorActionPreference = "Stop"
$TagWasExplicit = -not [string]::IsNullOrWhiteSpace($Tag)

function Write-Step([string]$Message) {
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Invoke-Native {
    param([string[]]$Arguments)
    & docker @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "docker $($Arguments -join ' ') 执行失败（exit=$LASTEXITCODE）"
    }
}

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    if ($Push -and -not $TagWasExplicit) {
        throw "推送时必须显式指定 -Tag 新版本，避免复用 pyproject.toml 中的已发布版本。"
    }

    # ---- 版本 / 提交 / 时间 -------------------------------------------------
    $pyproject = Get-Content -Raw (Join-Path $Root "pyproject.toml")
    $match = [regex]::Match($pyproject, '(?m)^version\s*=\s*"([^"]+)"')
    $ProjectVersion = if ($match.Success) { $match.Groups[1].Value } else { "dev" }
    if (-not $Tag) { $Tag = $ProjectVersion }
    $TagBase = ($Tag -split '-', 2)[0]
    if ($TagBase -ne $ProjectVersion) {
        throw "镜像标签 $Tag 与 pyproject.toml 版本 $ProjectVersion 不一致；请先同步版本号再构建。"
    }
    if ($Push) {
        $releaseTag = "refs/tags/v$Tag"
        $workingTreeStatus = git status --porcelain --untracked-files=all
        if ($workingTreeStatus) {
            throw "发布前必须提交或移除全部跟踪/未跟踪改动。"
        }
        & git remote get-url origin *> $null
        if ($LASTEXITCODE -ne 0) {
            throw "发布前必须配置 origin，以检查远端是否已有该版本标签。"
        }
        & git show-ref --verify --quiet $releaseTag
        if ($LASTEXITCODE -eq 0) {
            throw "本地标签 $releaseTag 已存在，拒绝重复发布。"
        }
        $remoteTags = git ls-remote --tags origin $releaseTag "${releaseTag}^{}"
        if ($LASTEXITCODE -ne 0) {
            throw "无法检查 origin 上的发布标签；为避免覆盖，取消推送。"
        }
        if ($remoteTags) {
            throw "远端标签 $releaseTag 已存在，拒绝覆盖已发布版本。"
        }
    }
    $VcsRef = "unknown"
    try {
        $ref = git rev-parse --short HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and $ref) { $VcsRef = $ref.Trim() }
    } catch { }
    $BuildDate = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

    $FullImage = if ($Registry) { "$($Registry.TrimEnd('/'))/$ImageName" } else { $ImageName }
    if (-not $Platforms) {
        $Platforms = if ($env:DOCKER_DEFAULT_PLATFORM) { $env:DOCKER_DEFAULT_PLATFORM } else { "linux/amd64" }
    }
    $IsMultiArch = $Platforms.Contains(",")
    if ($IsMultiArch -and -not $Push) {
        throw "多架构构建（$Platforms）必须配合 -Push：Docker 无法把多架构镜像加载到本地。"
    }

    Write-Host "镜像:      $FullImage"
    $publishLatest = (-not $Push) -or ($Tag -eq $ProjectVersion)
    $tagSummary = if ($publishLatest) { "$Tag, latest" } else { $Tag }
    Write-Host "标签:      $tagSummary"
    Write-Host "平台:      $Platforms"
    if ($AptMirror) { Write-Host "apt 镜像:  $AptMirror" }
    if ($PipIndexUrl) { Write-Host "pip 镜像:  $PipIndexUrl" }
    if ($proxyUrl) { Write-Host "构建代理:  $proxyUrl" }
    Write-Host "版本号:    $Tag (rev=$VcsRef, built=$BuildDate)"
    Write-Host ""

    # ---- 准备 buildx builder（多架构与 --push 需要 docker-container 驱动）--
    $builders = (& docker buildx ls --format "{{.Name}}" 2>$null) -split "`r?`n"
    if ($builders -notcontains $Builder) {
        Write-Step "创建 buildx builder: $Builder"
        Invoke-Native @("buildx", "create", "--name", $Builder, "--driver", "docker-container") | Out-Null
    }
    Invoke-Native @("buildx", "inspect", "--builder", $Builder, "--bootstrap") | Out-Null

    # ---- 代理（可选）-------------------------------------------------------
    # 容器内的 127.0.0.1 不是宿主机。Docker Desktop 需把本机代理地址
    # 换成 host.docker.internal；Linux 上请直接用宿主机网关 IP。
    $proxyUrl = ""
    if ($Proxy) {
        $proxyUrl = $Proxy.Trim()
        if ($proxyUrl -match "^(https?://)?(127\.0\.0\.1|localhost)(:.*)?$") {
            $port = if ($proxyUrl -match ":(\d+)/?$") { $Matches[1] } else { "7890" }
            $proxyUrl = "http://host.docker.internal:$port"
            Write-Host "提示：已把本机代理转换为容器可访问地址 $proxyUrl" -ForegroundColor Yellow
        }
        if ($proxyUrl -notmatch "^https?://") { $proxyUrl = "http://$proxyUrl" }
    }

    # ---- 组装构建参数 -------------------------------------------------------
    $buildArgs = @(
        "buildx", "build",
        "--builder", $Builder,
        "--platform", $Platforms,
        "--tag", "${FullImage}:$Tag",
        "--build-arg", "APP_VERSION=$Tag",
        "--build-arg", "VCS_REF=$VcsRef",
        "--build-arg", "BUILD_DATE=$BuildDate"
    )
    if ($publishLatest) {
        $buildArgs += @("--tag", "${FullImage}:latest")
    }
    if ($PipIndexUrl) {
        $buildArgs += @("--build-arg", "PIP_INDEX_URL=$PipIndexUrl")
    }
    if ($AptMirror) {
        $buildArgs += @("--build-arg", "APT_MIRROR=$AptMirror")
    }
    if ($proxyUrl) {
        $buildArgs += @("--build-arg", "HTTP_PROXY=$proxyUrl")
        $buildArgs += @("--build-arg", "HTTPS_PROXY=$proxyUrl")
        $buildArgs += @("--build-arg", "NO_PROXY=localhost,127.0.0.1,::1")
    }
    if ($NoCache) { $buildArgs += "--no-cache" }
    if ($Push) {
        $buildArgs += "--push"
    } else {
        $buildArgs += "--load"
    }
    $buildArgs += "."

    # ---- 执行 ---------------------------------------------------------------
    Write-Step "开始构建"
    Invoke-Native $buildArgs

    Write-Host ""
    Write-Host "构建完成: $FullImage" -ForegroundColor Green
    if (-not $Push) {
        Write-Host "本地验证：docker run --rm -p 8000:8000 --env-file .env $FullImage`:$Tag"
    } elseif ($publishLatest) {
        Write-Host "已推送：$FullImage`:$Tag 和 $FullImage`:latest"
    } else {
        Write-Host "已推送：$FullImage`:$Tag（预发布标签，不更新 latest）"
    }
}
finally {
    Pop-Location
}
