"""
디스코드 체크 확인 봇

명령어 (음성 채널에 들어가 있는 상태에서 입력)
1) !체크
   - 답장 없이 입력하면: !체크시작 으로 올린 가장 최근 체크 메시지를 찾아 확인
     (없으면 이모지 반응이 달린 가장 최근 메시지)
   - 메시지에 답장으로 입력하면: 그 메시지를 확인
   - !체크 메시지ID 로 입력하면: 그 메시지를 확인
2) !체크시작 [분]
   - 봇이 체크 메시지를 올리고, 정해진 시간(기본 3분)이 지나면
     반응하지 않은 사람 목록을 자동으로 알려줌
   - 예) !체크시작 5   → 5분 뒤 자동 확인
3) !출석부 [날짜]
   - 음성 채널에 들어오고 나간 기록(attendance.csv)으로 그날 참가한 사람 목록을 보여줌
   - 음성 채널에 들어가 있으면 그 채널만, 아니면 서버의 모든 음성 채널
   - 예) !출석부            → 오늘
         !출석부 2026-12-09 → 그 날짜
   - 기록은 봇이 켜져 있는 동안만 남음 (이 폴더의 attendance.csv, 엑셀로 열림)
4) !참가자
   - 지금 음성 채널에 들어와 있는 사람만 목록으로 보여줌
   - 음성 채널에 들어가 있으면 그 채널만, 아니면 서버의 모든 음성 채널
"""
import asyncio
import csv
import os
from datetime import datetime

import discord
from discord.ext import commands
from dotenv import load_dotenv

# 이 파일(check_bot.py)과 같은 폴더의 .env 에서 DISCORD_TOKEN 읽어오기
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
load_dotenv(ENV_PATH)
TOKEN = (os.getenv("DISCORD_TOKEN") or "").strip()
if not TOKEN:
    print("토큰을 찾지 못했어요.")
    print(f"이 폴더에 .env 파일이 있는지 확인하세요: {BASE_DIR}")
    print("없으면 같은 폴더의 setup.bat 을 다시 실행하세요.")
    input("Enter 를 누르면 창이 닫힙니다...")
    raise SystemExit(1)

DEFAULT_MINUTES = 3   # !체크시작 기본 대기 시간(분)
MAX_MINUTES = 60      # 최대 대기 시간(분)
SEARCH_LIMIT = 50     # 자동으로 찾을 때 거슬러 올라가 볼 메시지 수

intents = discord.Intents.default()
intents.members = True          # 서버 멤버 정보
intents.voice_states = True     # 음성 채널 참가자 정보
intents.message_content = True  # !체크 같은 명령어 읽기

bot = commands.Bot(command_prefix="!", intents=intents)


# ───────────────────────── 출석 기록 ─────────────────────────
ATTENDANCE_PATH = os.path.join(BASE_DIR, "attendance.csv")
ATTENDANCE_HEADER = ["날짜", "시간", "구분", "이름", "사용자ID", "채널", "채널ID", "서버ID"]
JOIN, LEAVE = "입장", "퇴장"


def log_attendance(event, member, channel):
    """입장/퇴장 한 줄을 attendance.csv 에 추가한다. (엑셀에서 한글이 안 깨지게 utf-8-sig)"""
    now = datetime.now()
    new_file = not os.path.exists(ATTENDANCE_PATH)
    with open(ATTENDANCE_PATH, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(ATTENDANCE_HEADER)
        writer.writerow([
            now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), event,
            member.display_name, member.id, channel.name, channel.id, channel.guild.id,
        ])


def read_attendance(date, guild_id, channel_id=None):
    """해당 날짜·서버(·채널)의 기록을 시간순으로 읽는다."""
    if not os.path.exists(ATTENDANCE_PATH):
        return []
    with open(ATTENDANCE_PATH, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f)
                if r["날짜"] == date and r["서버ID"] == str(guild_id)
                and (channel_id is None or r["채널ID"] == str(channel_id))]
    rows.sort(key=lambda r: r["시간"])
    return rows


def summarize_attendance(rows, date, now=None):
    """사람별로 첫 입장 시간, 마지막 퇴장 시간, 총 참여 시간을 계산한다."""
    now = now or datetime.now()
    people = {}  # 사용자ID -> 정보
    for r in rows:
        t = datetime.strptime(f"{r['날짜']} {r['시간']}", "%Y-%m-%d %H:%M:%S")
        p = people.setdefault(r["사용자ID"], {
            "name": r["이름"], "first": t, "last_leave": None,
            "joined_at": None, "seconds": 0, "channels": [],
        })
        p["name"] = r["이름"]  # 가장 최근 닉네임으로
        if r["채널"] not in p["channels"]:
            p["channels"].append(r["채널"])
        if r["구분"] == JOIN:
            if p["joined_at"] is None:
                p["joined_at"] = t
        else:  # 퇴장
            if p["joined_at"] is not None:
                p["seconds"] += (t - p["joined_at"]).total_seconds()
                p["joined_at"] = None
            p["last_leave"] = t

    # 아직 나가지 않은 사람: 오늘이면 지금까지, 지난 날짜면 그날 자정까지
    end_of_day = datetime.strptime(date + " 23:59:59", "%Y-%m-%d %H:%M:%S")
    until = min(now, end_of_day)
    for p in people.values():
        p["still_in"] = p["joined_at"] is not None
        if p["still_in"]:
            p["seconds"] += max(0, (until - p["joined_at"]).total_seconds())
    return sorted(people.values(), key=lambda p: p["first"])


def format_minutes(seconds):
    minutes = int(seconds // 60)
    return f"{minutes // 60}시간 {minutes % 60}분" if minutes >= 60 else f"{minutes}분"


@bot.event
async def on_ready():
    print(f"로그인 완료: {bot.user}")
    # 봇이 켜질 때 이미 음성 채널에 있던 사람도 입장으로 기록
    for guild in bot.guilds:
        for channel in guild.voice_channels:
            for member in channel.members:
                if not member.bot:
                    log_attendance(JOIN, member, channel)


@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot or before.channel == after.channel:
        return  # 봇이거나, 마이크 음소거 같은 상태 변경이면 무시
    if before.channel is not None:
        log_attendance(LEAVE, member, before.channel)
    if after.channel is not None:
        log_attendance(JOIN, member, after.channel)


async def build_report(target, voice_channel):
    """target 메시지에 반응하지 않은 음성 채널 인원을 정리한 문장을 만든다."""
    target = await target.channel.fetch_message(target.id)  # 최신 반응 상태 다시 읽기

    # 어떤 이모지든 반응을 남긴 사람 모으기
    checked_ids = set()
    for reaction in target.reactions:
        async for user in reaction.users():
            checked_ids.add(user.id)

    # 음성 채널 인원 중 반응 안 한 사람 (봇은 제외)
    members = [m for m in voice_channel.members if not m.bot]
    not_checked = [m for m in members if m.id not in checked_ids]

    total = len(members)
    done = total - len(not_checked)
    if not members:
        return f"**{voice_channel.name}** 에 사람이 없어요."
    if not not_checked:
        return f"🎉 {voice_channel.name} 전원 체크 완료! ({done}/{total})"
    names = "\n".join(f"- {m.display_name}" for m in not_checked)
    return f"**{voice_channel.name}** 체크 현황 ({done}/{total})\n체크 안 한 사람:\n{names}"


CHECK_START_MARK = "📢"  # !체크시작 으로 봇이 올린 체크 메시지의 첫 글자


async def find_latest_check_message(ctx):
    """명령어보다 앞의 메시지 중 확인할 체크 메시지를 찾는다.

    1순위: !체크시작 으로 봇이 올린 가장 최근 체크 메시지
    2순위: 사람이 올린 메시지 중 이모지 반응이 달린 가장 최근 메시지
    (봇이 올린 결과 메시지와 ! 로 시작하는 명령어 메시지는 건너뜀)
    """
    fallback = None
    async for msg in ctx.channel.history(limit=SEARCH_LIMIT, before=ctx.message):
        if msg.author == bot.user:
            if msg.content.startswith(CHECK_START_MARK):
                return msg
            continue
        if fallback is None and msg.reactions and not msg.content.startswith("!"):
            fallback = msg
    return fallback


@bot.command(name="체크")
async def check(ctx, message_id: int = None):
    if ctx.author.voice is None:
        await ctx.send("먼저 음성 채널에 들어가 있어야 해요.")
        return
    voice_channel = ctx.author.voice.channel

    # 확인할 메시지 고르기: 답장 > 메시지 ID > 자동 찾기
    if ctx.message.reference:
        target = await ctx.channel.fetch_message(ctx.message.reference.message_id)
    elif message_id:
        target = await ctx.channel.fetch_message(message_id)
    else:
        target = await find_latest_check_message(ctx)
        if target is None:
            await ctx.send("이모지 반응이 달린 최근 메시지를 찾지 못했어요. 메시지에 답장으로 `!체크` 를 입력해 주세요.")
            return

    report = await build_report(target, voice_channel)
    await target.reply(report, mention_author=False)


@bot.command(name="체크시작")
async def check_start(ctx, minutes: int = DEFAULT_MINUTES):
    if ctx.author.voice is None:
        await ctx.send("먼저 음성 채널에 들어가 있어야 해요.")
        return
    if not 1 <= minutes <= MAX_MINUTES:
        await ctx.send(f"시간은 1~{MAX_MINUTES}분 사이로 입력해 주세요. 예) `!체크시작 3`")
        return
    voice_channel = ctx.author.voice.channel

    target = await ctx.send(
        f"📢 **{voice_channel.name}** 체크해 주세요! 아무 이모지로 반응하면 돼요.\n"
        f"⏰ {minutes}분 뒤에 반응 안 한 사람을 알려드릴게요."
    )
    try:
        await target.add_reaction("✅")  # 누르기 쉽게 미리 달아 둠 (봇은 집계에서 제외)
    except discord.Forbidden:
        pass  # '반응 추가' 권한이 없으면 그냥 넘어감

    await asyncio.sleep(minutes * 60)

    try:
        report = await build_report(target, voice_channel)
        await target.reply(f"⏰ {minutes}분 지났어요!\n{report}", mention_author=False)
    except discord.NotFound:
        # 기다리는 동안 체크 메시지가 삭제된 경우
        await ctx.send(f"⚠️ 체크 메시지가 삭제되어서 결과를 알려드릴 수 없어요. 다시 `!체크시작 {minutes}` 를 입력해 주세요.")


@bot.command(name="출석부")
async def attendance(ctx, date: str = None):
    date = date or datetime.now().strftime("%Y-%m-%d")
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        await ctx.send("날짜는 `2026-12-09` 처럼 입력해 주세요. 예) `!출석부 2026-12-09`")
        return

    channel = ctx.author.voice.channel if ctx.author.voice else None
    rows = read_attendance(date, ctx.guild.id, channel.id if channel else None)
    where = f"**{channel.name}**" if channel else "**모든 음성 채널**"
    if not rows:
        await ctx.send(f"{date} {where} 출석 기록이 없어요.")
        return

    people = summarize_attendance(rows, date)
    lines = [f"📋 {date} {where} 출석부 ({len(people)}명)"]
    for i, p in enumerate(people, 1):
        leave = "참여 중" if p["still_in"] else f"{p['last_leave']:%H:%M} 퇴장"
        line = f"{i}. {p['name']} - {p['first']:%H:%M} 입장, {leave} (총 {format_minutes(p['seconds'])})"
        if channel is None:
            line += f" [{', '.join(p['channels'])}]"
        lines.append(line)

    # 디스코드 메시지 길이 제한(2000자)에 맞춰 나눠 보내기
    chunk = ""
    for line in lines:
        if len(chunk) + len(line) + 1 > 1900:
            await ctx.send(chunk)
            chunk = ""
        chunk += line + "\n"
    if chunk:
        await ctx.send(chunk)


@bot.command(name="참가자")
async def participants(ctx):
    if ctx.author.voice:
        channels = [ctx.author.voice.channel]
    else:
        channels = ctx.guild.voice_channels

    lines = []
    total = 0
    for channel in channels:
        members = [m for m in channel.members if not m.bot]
        if not members:
            continue
        total += len(members)
        lines.append(f"🔊 **{channel.name}** ({len(members)}명)")
        lines.extend(f"{i}. {m.display_name}" for i, m in enumerate(members, 1))

    if not lines:
        where = f"**{channels[0].name}**" if ctx.author.voice else "음성 채널"
        await ctx.send(f"지금 {where} 에 들어와 있는 사람이 없어요.")
        return
    header = f"👥 지금 참가 중인 사람 ({total}명)"
    await ctx.send("\n".join([header] + lines)[:1990])


@check.error
@check_start.error
async def command_error(ctx, error):
    if isinstance(error, commands.BadArgument):
        await ctx.send("숫자를 정확히 입력해 주세요. 예) `!체크시작 3`, `!체크 메시지ID`")
    elif isinstance(error, commands.CommandInvokeError) and isinstance(error.original, discord.NotFound):
        await ctx.send("메시지를 찾지 못했어요. 같은 채널의 메시지인지 확인해 주세요.")
    else:
        raise error


bot.run(TOKEN)
