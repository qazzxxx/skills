#!/usr/bin/env bash
# 一键安装 qazzxxx/skills 中的全部（或指定）skill 到本机各 Agent 的技能目录。
# 兼容 macOS 自带 bash 3.2，无第三方依赖。
set -euo pipefail

REPO="${SKILLS_REPO:-qazzxxx/skills}"
REF="${SKILLS_REF:-main}"
MODE="copy"            # copy | link
LIST_ONLY=0
ONLY_SKILLS=()
TARGET_NAMES=()
TARGET_DIRS=()
CUSTOM_DIRS=()
SRC=""
CLEANUP_DIR=""

log() { printf '%s\n' "$*"; }
die() { printf '错误：%s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
用法: bash install.sh [选项]

把 qazzxxx/skills 仓库里的 skill 安装到本机 Agent 技能目录（默认全部 skill）。

选项:
  -s, --skill <name>    只安装指定 skill（可逗号分隔或重复多次）；默认全部
  -t, --target <list>   目标 Agent，逗号分隔: workbuddy,claude,codex,agents,codebuddy
                        默认自动检测本机已存在的 Agent 目录（含 WorkBuddy）
  -d, --dir <path>      直接指定安装目录（可重复多次，与 --target 叠加）
      --link            用符号链接安装（缓存仓库到 ~/.local/share/qazz-skills，需 git）
      --repo <owner/repo> 指定仓库，默认 qazzxxx/skills（也可用环境变量 SKILLS_REPO）
      --ref <branch|tag>  指定分支或标签，默认 main（也可用环境变量 SKILLS_REF）
  -l, --list            只列出可用 skill 与检测到的安装目录，不写入
  -h, --help            显示帮助

示例:
  bash install.sh                          # 所有 skill → 自动检测到的 Agent 目录
  bash install.sh --target workbuddy       # 只装到 WorkBuddy (~/.workbuddy/skills)
  bash install.sh --skill fengsu-petty-cash --target claude,codex
  bash install.sh --link --target workbuddy
  curl -fsSL https://raw.githubusercontent.com/qazzxxx/skills/main/install.sh | bash
EOF
}

add_comma_items() { # $1=kind(skill|target) $2=逗号分隔列表
  local kind="$1" raw="$2" item
  raw="$(printf '%s' "$raw" | tr ',' '\n')"
  while IFS= read -r item; do
    item="$(printf '%s' "$item" | tr -d '[:space:]')"
    [ -n "$item" ] || continue
    if [ "$kind" = "skill" ]; then ONLY_SKILLS+=("$item"); else TARGET_NAMES+=("$item"); fi
  done <<LIST_EOF
$raw
LIST_EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -s|--skill)   [ $# -ge 2 ] || die "--skill 缺少参数"; add_comma_items skill "$2"; shift 2 ;;
    -t|--target)  [ $# -ge 2 ] || die "--target 缺少参数"; add_comma_items target "$2"; shift 2 ;;
    -d|--dir)     [ $# -ge 2 ] || die "--dir 缺少参数"; CUSTOM_DIRS+=("$2"); shift 2 ;;
    --link)       MODE="link"; shift ;;
    --repo)       [ $# -ge 2 ] || die "--repo 缺少参数"; REPO="$2"; shift 2 ;;
    --ref)        [ $# -ge 2 ] || die "--ref 缺少参数"; REF="$2"; shift 2 ;;
    -l|--list)    LIST_ONLY=1; shift ;;
    -h|--help)    usage; exit 0 ;;
    *)            die "未知参数：${1}（用 --help 查看用法）" ;;
  esac
done

target_home() {
  case "$1" in
    workbuddy)             printf '%s/.workbuddy/skills' "$HOME" ;;
    claude|claude-code)    printf '%s/.claude/skills' "$HOME" ;;
    codex)                 printf '%s/.codex/skills' "$HOME" ;;
    agents|universal)      printf '%s/.agents/skills' "$HOME" ;;
    codebuddy)             printf '%s/.codebuddy/skills' "$HOME" ;;
    *) die "未知目标：${1}（可选 workbuddy / claude / codex / agents / codebuddy，或用 --dir 指定目录）" ;;
  esac
}

expand_path() {
  case "$1" in
    "~") printf '%s' "$HOME" ;;
    "~/"*) printf '%s/%s' "$HOME" "${1#\~/}" ;;
    *) printf '%s' "$1" ;;
  esac
}

resolve_source() {
  local local_base=""
  if [ -n "${SKILLS_SOURCE:-}" ]; then
    local_base="$SKILLS_SOURCE"
  elif [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
    local_base="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  fi

  if [ -n "$local_base" ] && [ -d "$local_base/skills" ]; then
    SRC="$local_base"
    return 0
  fi

  if [ "$MODE" = "link" ]; then
    command -v git >/dev/null 2>&1 || die "--link 模式需要 git"
    local cache="${XDG_DATA_HOME:-$HOME/.local/share}/qazz-skills"
    if [ -d "$cache/.git" ]; then
      git -C "$cache" fetch --quiet --depth 1 origin "$REF" || die "更新缓存仓库失败：$cache"
      git -C "$cache" checkout --quiet FETCH_HEAD || die "切换缓存仓库版本失败：$REF"
    else
      mkdir -p "$(dirname "$cache")"
      git clone --quiet --depth 1 --branch "$REF" "https://github.com/${REPO}.git" "$cache" \
        || die "克隆仓库失败：https://github.com/${REPO}.git"
    fi
    SRC="$cache"
  else
    command -v curl >/dev/null 2>&1 || die "需要 curl 来下载仓库"
    command -v tar >/dev/null 2>&1 || die "需要 tar 来解压仓库"
    CLEANUP_DIR="$(mktemp -d 2>/dev/null || mktemp -d -t qazz-skills)"
    trap 'rm -rf "$CLEANUP_DIR"' EXIT
    local tarball="$CLEANUP_DIR/repo.tar.gz"
    curl -fsSL "https://github.com/${REPO}/archive/refs/heads/${REF}.tar.gz" -o "$tarball" \
      || die "下载仓库失败：${REPO}@${REF}（也可改用 --ref 指定分支/标签，或设置 SKILLS_REPO）"
    tar -xzf "$tarball" -C "$CLEANUP_DIR" || die "解压仓库失败"
    local top="" cand
    for cand in "$CLEANUP_DIR"/*; do
      if [ -d "$cand" ]; then top="$cand"; break; fi
    done
    [ -n "$top" ] || die "解压仓库后未找到目录"
    SRC="$top"
  fi

  [ -d "$SRC/skills" ] || die "仓库中未找到 skills/ 目录：$SRC"
}

resolve_targets() {
  local name dir root
  if [ ${#CUSTOM_DIRS[@]} -eq 0 ] && [ ${#TARGET_NAMES[@]} -eq 0 ]; then
    for name in workbuddy claude codex agents; do
      dir="$(target_home "$name")"
      root="$(dirname "$dir")"
      if [ -d "$root" ]; then
        TARGET_DIRS+=("$dir")
      fi
    done
    if [ ${#TARGET_DIRS[@]} -eq 0 ]; then
      TARGET_DIRS=("$(target_home workbuddy)")
    fi
  else
    for name in ${TARGET_NAMES[@]+"${TARGET_NAMES[@]}"}; do
      TARGET_DIRS+=("$(target_home "$name")")
    done
    for dir in ${CUSTOM_DIRS[@]+"${CUSTOM_DIRS[@]}"}; do
      TARGET_DIRS+=("$(expand_path "$dir")")
    done
  fi
}

skill_exists() {
  local want="$1" d
  for d in "$SRC"/skills/*/; do
    [ -f "${d}SKILL.md" ] || continue
    if [ "$(basename "$d")" = "$want" ]; then return 0; fi
  done
  return 1
}

install_one() {
  local src="$1" root="$2" name="$3" dest
  dest="$root/$name"
  [ -n "$name" ] || die "skill 名称为空"
  case "$dest" in /|"$HOME"|"") die "拒绝写入非法目标：$dest" ;; esac
  mkdir -p "$root"
  if [ "$MODE" = "link" ]; then
    rm -rf "$dest"
    ln -s "$src" "$dest"
  else
    rm -rf "$dest"
    cp -R "$src" "$dest"
    find "$dest" \( -name '.DS_Store' -o -name '__pycache__' \) -prune -exec rm -rf {} + 2>/dev/null || true
  fi
}

show_path() {
  case "$1" in
    "$HOME"/*) printf '~/%s' "${1#"$HOME"/}" ;;
    *) printf '%s' "$1" ;;
  esac
}

resolve_source
resolve_targets

AVAILABLE=()
for d in "$SRC"/skills/*/; do
  [ -f "${d}SKILL.md" ] || continue
  AVAILABLE+=("$(basename "$d")")
done
[ ${#AVAILABLE[@]} -gt 0 ] || die "仓库里没有找到任何包含 SKILL.md 的 skill"

SELECTED=()
if [ ${#ONLY_SKILLS[@]} -eq 0 ]; then
  SELECTED=(${AVAILABLE[@]+"${AVAILABLE[@]}"})
else
  for s in "${ONLY_SKILLS[@]}"; do
    skill_exists "$s" || die "仓库中没有这个 skill：${s}（可用：${AVAILABLE[*]}）"
    SELECTED+=("$s")
  done
fi

if [ "$LIST_ONLY" = "1" ]; then
  log "可用 skill（${#AVAILABLE[@]} 个）："
  for s in "${AVAILABLE[@]}"; do
    desc="$(awk '/^description:/ {sub(/^description: */, ""); print; exit}' "$SRC/skills/$s/SKILL.md")"
    log "  - ${s}：${desc}"
  done
  log ""
  log "检测到的安装目录（模式：${MODE}）："
  for t in "${TARGET_DIRS[@]}"; do
    log "  - $(show_path "$t")"
  done
  exit 0
fi

for t in "${TARGET_DIRS[@]}"; do
  for s in "${SELECTED[@]}"; do
    install_one "$SRC/skills/$s" "$t" "$s"
  done
done

log "已安装 ${#SELECTED[@]} 个 skill（${SELECTED[*]}，模式：${MODE}）到 ${#TARGET_DIRS[@]} 个目录："
for t in "${TARGET_DIRS[@]}"; do
  log "  - $(show_path "$t")"
done
log "重启或新开 Agent 会话后生效；之后可重新运行本脚本更新。"
