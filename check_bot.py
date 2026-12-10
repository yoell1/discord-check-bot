"""
디스코드 체크 확인 봇

명령어 (!참가자 를 뺀 모든 명령어는 '서버 관리' 권한이 있거나 !권한추가 로 권한을 받은 사람만 사용)
0) !기능 / !기능 켜기 이름 / !기능 끄기 이름 — 원하는 기능만 켜서 사용 (처음엔 '체크' 만 켜져 있음)
   이름: 체크, 출석부, 자동알림, 통계, 참가자
1) !체크  (음성 채널에 들어가 있는 상태에서)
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
   - 예) !출석부              → 오늘
         !출석부 2026-12-9    → 그 날짜 (2026.12.9, 12/9, 12월 9일, 9일, 1209, 어제 등도 가능)
   - 기록은 봇이 켜져 있는 동안만 남음 (이 폴더의 attendance.csv, 엑셀로 열림)
4) !참가자
   - 지금 음성 채널에 들어와 있는 사람만 목록으로 보여줌
   - 음성 채널에 들어가 있으면 그 채널만, 아니면 서버의 모든 음성 채널
5) !출석기준 — 출석/지각/결석 기준 (수업 시작 시각, 지각 기준, 최소 참여 시간, 수강생 명단 역할)
   - !출석기준 알림 #채널 : 지각 기준 시각이 되면 '아직 안 온 사람' 을 그 채널에 자동으로 올림
   - !체크시작 메시지에 이모지를 누르면 음성 채널에 없어도 그날 '출석(체크)' 로 인정
6) !출석통계 [시작날짜] [끝날짜] — 기간 동안 사람별 출석·지각·결석 일수와 출석률
   - 토·일요일, 공휴일(대체공휴일 포함), !휴강 으로 정한 날은 수업일에서 빠짐
   - !휴강 12-24 / !휴강취소 12-24 : 휴강일 직접 지정
   - !보강 12-27 / !보강취소 12-27 : 주말·공휴일이라도 수업한 날로 직접 지정
   - !휴강목록 : 휴강일·보강일 보기
7) !권한추가 @이름(또는 @역할) / !권한삭제 @이름 / !권한목록
   - !출석부 는 '서버 관리' 권한이 있는 사람과, 권한을 받은 사람만 쓸 수 있음
   - 권한이 있는 사람은 다른 사람(또는 역할)에게 권한을 주거나 뺄 수 있음
   - 준 권한은 이 폴더의 access.json 에 저장되어 봇을 껐다 켜도 유지됨
"""
import asyncio
import csv
import json
import os
import re
import sys
import tempfile
import traceback
import zlib
from datetime import datetime, timedelta
from typing import Union

import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv

try:
    import holidays as _holidays  # 한국 공휴일 (설날·추석·대체공휴일 포함)
except ImportError:
    _holidays = None

# run_bot.bat 에 알려주는 종료 코드
EXIT_ALREADY_RUNNING = 2  # 이미 같은 봇이 켜져 있음 → 다시 켜지 않음
EXIT_TOKEN_PROBLEM = 3    # 토큰이 없거나 틀림 → 다시 켜지 않음

# 이 파일(check_bot.py)과 같은 폴더의 .env 에서 DISCORD_TOKEN 읽어오기
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
load_dotenv(ENV_PATH)
TOKEN = (os.getenv("DISCORD_TOKEN") or "").strip()
if not TOKEN:
    print("토큰이 없어요.")
    print(f"이 폴더에 .env 파일이 있는지 확인하세요: {BASE_DIR}")
    print("없으면 같은 폴더의 setup.bat 을 다시 실행하세요.")
    sys.exit(EXIT_TOKEN_PROBLEM)


def ensure_single_instance():
    """같은 토큰으로 봇이 이미 켜져 있으면 종료한다. (답장이 두 번씩 나가는 것 방지)

    임시 폴더의 잠금 파일을 잠가 두고, 이미 잠겨 있으면 다른 봇이 켜져 있는 것.
    봇이 꺼지면(강제 종료 포함) 잠금도 자동으로 풀린다. 네트워크를 쓰지 않아 방화벽 창이 뜨지 않음.
    """
    name = f"discord-bot-{zlib.crc32(TOKEN.encode()):08x}.lock"  # 토큰마다 다른 잠금 파일
    lock_file = open(os.path.join(tempfile.gettempdir(), name), "a+")
    try:
        if os.name == "nt":
            import msvcrt
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("이미 이 봇이 켜져 있어요. 두 개를 동시에 켤 수 없어서 이 창은 닫힙니다.")
        print("(작업 표시줄에 최소화된 검은 창이 있는지 확인하세요)")
        sys.exit(EXIT_ALREADY_RUNNING)
    return lock_file  # 프로그램이 끝날 때까지 열어 둬야 잠금이 유지됨


_instance_lock = ensure_single_instance()

DEFAULT_MINUTES = 3   # !체크시작 기본 대기 시간(분)
MAX_MINUTES = 60      # 최대 대기 시간(분)
SEARCH_LIMIT = 50     # 자동으로 찾을 때 거슬러 올라가 볼 메시지 수

intents = discord.Intents.default()
intents.members = True          # 서버 멤버 정보
intents.voice_states = True     # 음성 채널 참가자 정보
intents.message_content = True  # !체크 같은 명령어 읽기

# 봇 메시지로는 어떤 알림(@everyone, @사람, @역할)도 가지 않게 막음
bot = commands.Bot(command_prefix="!", intents=intents,
                   allowed_mentions=discord.AllowedMentions.none())


def show(name):
    """닉네임·채널 이름을 디스코드에 그대로 보이게 (*, _, @ 같은 글자가 서식/알림으로 바뀌지 않게)"""
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(name)))


def split_message(text, limit=1900):
    """디스코드 메시지 길이 제한(2000자)에 맞게 줄 단위로 나눈다."""
    chunks, chunk = [], ""
    for line in text.split("\n"):
        while len(line) > limit:  # 한 줄이 너무 길면 자름
            chunks.append(line[:limit])
            line = line[limit:]
        if chunk and len(chunk) + len(line) + 1 > limit:
            chunks.append(chunk.rstrip("\n"))
            chunk = ""
        chunk += line + "\n"
    if chunk.strip():
        chunks.append(chunk.rstrip("\n"))
    return chunks


async def send_long(ctx, text, reply_to=None):
    """긴 메시지는 여러 개로 나눠 보낸다. reply_to 가 있으면 첫 메시지는 그 메시지에 답장으로."""
    for i, chunk in enumerate(split_message(text)):
        if i == 0 and reply_to is not None:
            await reply_to.reply(chunk, mention_author=False)
        else:
            await ctx.send(chunk)


def tracked_channel(channel):
    """출석으로 셀 채널이면 그대로, 아니면 None. (잠수(AFK) 채널은 출석으로 세지 않음)"""
    if channel is None or channel == channel.guild.afk_channel:
        return None
    return channel


def voice_channels_of(guild):
    """일반 음성 채널 + 스테이지 채널 (잠수 채널 제외)"""
    return [c for c in list(guild.voice_channels) + list(guild.stage_channels)
            if tracked_channel(c) is not None]


# ───────────────────────── 출석 기록 ─────────────────────────
ATTENDANCE_PATH = os.path.join(BASE_DIR, "attendance.csv")
ATTENDANCE_HEADER = ["날짜", "시간", "구분", "이름", "사용자ID", "채널", "채널ID", "서버ID"]
JOIN, LEAVE = "입장", "퇴장"
CHECK = "체크"  # 체크 메시지에 이모지를 누른 기록 (음성 채널 없이 출석 인정)
CHECK_START_MARK = "📢"  # 봇이 올린 체크 메시지의 첫 글자


LAST_SEEN_PATH = os.path.join(BASE_DIR, "last_seen.txt")  # 봇이 마지막으로 살아 있던 시각


# attendance.csv 가 엑셀에 열려 있으면 윈도우가 저장을 막는다.
# 그동안의 기록은 attendance_pending.csv 에 모아 두었다가, 엑셀을 닫으면 원래 파일로 옮긴다.
PENDING_PATH = os.path.join(BASE_DIR, "attendance_pending.csv")
_memory_pending = []  # 임시 파일까지 막혔을 때 마지막으로 보관하는 곳


def decode_csv_text(data):
    """파일 내용을 글자로 바꾼다. 엑셀(한국어 윈도우)에서 '저장'하면 cp949 로 바뀌므로 둘 다 처리."""
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


def ensure_utf8(path):
    """엑셀이 cp949 로 저장해 버린 파일이면 utf-8(BOM) 로 되돌린다. (섞여서 깨지는 것 방지)"""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return
    with open(path, "rb") as f:
        if f.read(3) == b"\xef\xbb\xbf":
            return  # 정상(utf-8 BOM) — 파일 전체를 읽을 필요 없음
        f.seek(0)
        data = f.read()
    try:
        data.decode("utf-8")
        return
    except UnicodeDecodeError:
        pass
    text = decode_csv_text(data)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(text)


def append_rows(path, rows):
    """path 에 rows 를 추가한다. 파일이 잠겨 있으면 OSError. (엑셀에서 한글이 안 깨지게 utf-8-sig)"""
    ensure_utf8(path)
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(ATTENDANCE_HEADER)
        writer.writerows(rows)


def normalize_row(r):
    """엑셀에서 바뀐 날짜·시간 모양(2026/12/9, 9:05 등)을 원래 모양으로 맞춘다. 알 수 없는 줄은 None."""
    if len(r) < len(ATTENDANCE_HEADER):
        return None
    r = [c.strip() for c in r[:len(ATTENDANCE_HEADER)]]
    nums = re.findall(r"\d+", r[0])
    if len(nums) != 3:
        return None
    try:
        date = datetime(int(nums[0]), int(nums[1]), int(nums[2])).strftime("%Y-%m-%d")
        t = [int(x) for x in re.findall(r"\d+", r[1])] + [0, 0]
        if "오후" in r[1] and t[0] < 12:
            t[0] += 12
        if "오전" in r[1] and t[0] == 12:
            t[0] = 0
        time = datetime(2000, 1, 1, t[0], t[1], t[2]).strftime("%H:%M:%S")
    except ValueError:
        return None
    if r[2] not in (JOIN, LEAVE, CHECK):
        return None
    r[3], r[5] = excel_unsafe(r[3]), excel_unsafe(r[5])
    return [date, time] + r[2:]


def read_rows(path):
    """path 의 행들을 [리스트] 로 읽는다. 파일이 없으면 빈 목록, 잠겨 있으면 OSError."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        text = decode_csv_text(f.read())
    rows = list(csv.reader(text.splitlines()))
    return [n for n in (normalize_row(r) for r in rows[1:]) if n]


def flush_pending():
    """모아 둔 기록을 attendance.csv 로 옮긴다. 아직 잠겨 있으면 그대로 둔다."""
    global _memory_pending
    try:
        waiting = read_rows(PENDING_PATH)
    except OSError:
        return False  # 임시 파일이 열려 있음 → 다음에 다시 시도
    waiting += _memory_pending
    if not waiting:
        return True
    try:
        append_rows(ATTENDANCE_PATH, waiting)
    except OSError:
        return False  # 아직 엑셀에 열려 있음
    _memory_pending = []
    try:
        os.remove(PENDING_PATH)
    except FileNotFoundError:
        pass
    except OSError:
        pass  # 지우지 못하면 다음에 또 옮겨지지만, 읽을 때 중복은 하나로 합쳐짐
    return True


FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def excel_safe(text):
    """엑셀이 수식으로 실행하지 않게, = + - @ 로 시작하는 글자 앞에 ' 를 붙인다."""
    text = str(text)
    return "'" + text if text.startswith(FORMULA_START) else text


def excel_unsafe(text):
    """excel_safe 로 붙인 ' 를 떼어 원래 이름으로 되돌린다."""
    return text[1:] if text.startswith("'") and text[1:].startswith(FORMULA_START) else text


def write_row(when, event, name, user_id, channel_name, channel_id, guild_id):
    """입장/퇴장 한 줄을 기록한다. attendance.csv 가 잠겨 있으면 임시 파일에 모아 둔다."""
    row = [when.strftime("%Y-%m-%d"), when.strftime("%H:%M:%S"), event,
           excel_safe(name), str(user_id), excel_safe(channel_name), str(channel_id), str(guild_id)]
    if flush_pending():  # 밀린 기록이 없거나 다 옮겼으면 바로 저장
        try:
            append_rows(ATTENDANCE_PATH, [row])
            return
        except OSError:
            pass
    try:
        append_rows(PENDING_PATH, [row])
        print("attendance.csv 가 열려 있어 기록을 잠시 따로 모아 둡니다. (엑셀을 닫으면 자동으로 합쳐짐)")
    except OSError:
        _memory_pending.append(row)


def log_attendance(event, member, channel, when=None):
    write_row(when or datetime.now(), event, member.display_name, member.id,
              channel.name, channel.id, channel.guild.id)


def read_all_attendance():
    """원래 파일 + 모아 둔 기록을 합쳐 날짜·시간순으로 돌려준다. (같은 줄이 두 번 있으면 하나만)"""
    raw = read_rows(ATTENDANCE_PATH)  # 엑셀이 열고 있어도 읽기는 됨
    try:
        raw += read_rows(PENDING_PATH)
    except OSError:
        pass
    raw += _memory_pending
    seen, rows = set(), []
    for r in raw:
        key = tuple(r)
        if key not in seen:
            seen.add(key)
            rows.append(dict(zip(ATTENDANCE_HEADER, r)))
    rows.sort(key=lambda r: (r["날짜"], r["시간"]))  # 같은 시각이면 기록된 순서 유지
    return rows


def open_sessions(rows):
    """기록상 아직 '입장' 상태인 사람들: {(서버ID, 사용자ID, 채널ID): 마지막 행}"""
    state = {}
    for r in rows:
        key = (r["서버ID"], r["사용자ID"], r["채널ID"])
        if r["구분"] == JOIN:
            state[key] = r
        elif r["구분"] == LEAVE:
            state.pop(key, None)
    return state


def save_last_seen():
    try:
        with open(LAST_SEEN_PATH, "w", encoding="utf-8") as f:
            f.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    except OSError:
        pass  # 백신 등이 잠깐 잡고 있으면 이번엔 건너뛰고 30초 뒤 다시


def load_last_seen():
    try:
        with open(LAST_SEEN_PATH, encoding="utf-8") as f:
            return datetime.strptime(f.read().strip(), "%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError):
        return None


@tasks.loop(seconds=30)
async def heartbeat():
    try:
        save_last_seen()
        flush_pending()  # 엑셀을 닫았으면 모아 둔 기록을 원래 파일로 옮김
    except Exception:
        traceback.print_exc()  # 어떤 오류가 나도 30초마다 반복하는 작업은 멈추지 않게


def reconcile_attendance(present, now=None, last_seen=None, guild_ids=None):
    """봇이 꺼져 있던 사이의 변화를 맞춘다.

    present: 지금 음성 채널에 있는 사람 {(서버ID, 사용자ID, 채널ID): (이름, 채널이름)}
    - 기록상 '입장' 인데 지금 그 채널에 없으면 → 봇이 마지막으로 살아 있던 시각에 '퇴장'
    - 지금 채널에 있는데 기록상 '입장' 상태가 아니면 → 지금 시각에 '입장'
    """
    now = now or datetime.now()
    left_at = last_seen if last_seen and last_seen <= now else now
    sessions = open_sessions(read_all_attendance())
    if guild_ids is not None:  # 출석부 기능이 켜진 서버만
        sessions = {k: r for k, r in sessions.items() if k[0] in guild_ids}
        present = {k: v for k, v in present.items() if k[0] in guild_ids}
    for key, r in sessions.items():
        if key not in present:
            joined = datetime.strptime(f"{r['날짜']} {r['시간']}", "%Y-%m-%d %H:%M:%S")
            write_row(max(left_at, joined), LEAVE, r["이름"], r["사용자ID"],
                      r["채널"], r["채널ID"], r["서버ID"])
    for key, (name, channel_name) in present.items():
        if key not in sessions:
            guild_id, user_id, channel_id = key
            write_row(now, JOIN, name, user_id, channel_name, channel_id, guild_id)


def read_attendance(guild_id, channel_id=None):
    """해당 서버(·채널)의 모든 기록을 시간순으로 읽는다. (자정을 넘긴 참여도 계산하려고 날짜로 자르지 않음)"""
    return [r for r in read_all_attendance()
            if r["서버ID"] == str(guild_id)
            and (channel_id is None or r["채널ID"] == str(channel_id) or r["구분"] == CHECK)]


def parse_date(text, today=None, allow_future=False):
    """여러 형식의 날짜를 'YYYY-MM-DD' 로 바꾼다. 알아볼 수 없으면 None.

    가능한 예: 2026-12-9, 2026.12.09, 2026/12/9, 2026년 12월 9일, 26-12-9,
              12-9, 12/9, 12.9, 12월 9일, 20261209, 1209, 오늘, 어제, 그제
    """
    """allow_future=False: 연도를 빼고 쓴 날짜가 미래면 작년으로 (지난 출석부를 볼 때)
    allow_future=True : 그대로 올해로 (휴강일·보강일처럼 앞으로의 날짜를 정할 때)"""
    today = today or datetime.now()
    text = (text or "").strip()
    words = {"오늘": 0, "어제": 1, "그제": 2, "그저께": 2}
    if not text or text in words:
        return (today - timedelta(days=words.get(text, 0))).strftime("%Y-%m-%d")

    nums = re.findall(r"\d+", text)
    if len(nums) == 1 and len(nums[0]) <= 2:  # '9일' 처럼 날짜만 → 이번 달 (미래면 지난달)
        try:
            day = today.replace(day=int(nums[0]))
        except ValueError:
            return None
        if day.date() > today.date() and not allow_future:
            prev_month = today.replace(day=1) - timedelta(days=1)
            try:
                day = prev_month.replace(day=int(nums[0]))
            except ValueError:
                return None
        return day.strftime("%Y-%m-%d")
    if len(nums) == 1:  # 숫자만 붙여 쓴 경우
        n = nums[0]
        if len(n) == 8:
            nums = [n[:4], n[4:6], n[6:]]
        elif len(n) == 6:
            nums = [n[:2], n[2:4], n[4:]]
        elif len(n) in (3, 4):
            nums = [n[:-2], n[-2:]]
        else:
            return None
    year_given = len(nums) == 3
    if len(nums) == 2:
        year, (month, day) = today.year, map(int, nums)
    elif len(nums) == 3:
        year, month, day = map(int, nums)
        if year < 100:
            year += 2000
    else:
        return None
    try:
        result = datetime(year, month, day)
        if not year_given and result.date() > today.date() and not allow_future:
            result = result.replace(year=year - 1)  # 1월에 '12-9' → 작년 12월 9일
        return result.strftime("%Y-%m-%d")
    except ValueError:
        return None


def build_sessions(rows):
    """입장~퇴장을 한 덩어리(세션)로 묶는다. 퇴장이 아직 없으면 끝 = None."""
    sessions, open_, latest_name = [], {}, {}  # open_: (사용자ID, 채널ID) -> 열린 세션
    for r in rows:
        t = datetime.strptime(f"{r['날짜']} {r['시간']}", "%Y-%m-%d %H:%M:%S")
        key = (r["사용자ID"], r["채널ID"])
        if r["구분"] == JOIN:
            if key not in open_:  # 이미 입장 상태면(중복 기록) 무시
                open_[key] = {"user": r["사용자ID"], "name": r["이름"], "channel": r["채널"],
                              "start": t, "end": None}
                sessions.append(open_[key])
        elif r["구분"] == LEAVE and key in open_:  # 짝이 없는 퇴장은 무시
            open_.pop(key)["end"] = t
        latest_name[r["사용자ID"]] = r["이름"]
    for sess in sessions:
        sess["name"] = latest_name[sess["user"]]  # 가장 최근 닉네임으로
    return sessions


def summarize_attendance(rows, date, now=None):
    """그날(00:00~24:00)에 걸친 참여만 잘라서 사람별로 정리한다.

    - 전날 밤에 들어와 자정을 넘긴 사람: 00:00 부터 계산하고 '전날부터' 표시
    - 자정이 지나서 나간 사람: 그날 24:00 까지만 계산하고 '자정 이후까지' 표시
    """
    now = now or datetime.now()
    day_start = datetime.strptime(date, "%Y-%m-%d")
    day_end = day_start + timedelta(days=1)
    people = {}
    for sess in build_sessions(rows):
        start, end = sess["start"], sess["end"]
        real_end = end or now
        if start >= day_end or real_end <= day_start:
            continue  # 그날과 겹치지 않음
        clip_start, clip_end = max(start, day_start), min(real_end, day_end)
        p = people.setdefault(sess["user"], {
            "user": sess["user"], "name": sess["name"], "first": clip_start, "from_yesterday": False,
            "last_leave": None, "still_in": False, "past_midnight": False,
            "seconds": 0, "channels": [],
        })
        p["name"] = sess["name"]
        p["seconds"] += max(0, (clip_end - clip_start).total_seconds())
        if clip_start < p["first"]:
            p["first"] = clip_start
        if start < day_start:
            p["from_yesterday"] = True
        if sess["channel"] not in p["channels"]:
            p["channels"].append(sess["channel"])
        if end is None and now < day_end:
            p["still_in"] = True
        elif real_end >= day_end:
            p["past_midnight"] = True
        elif p["last_leave"] is None or end > p["last_leave"]:
            p["last_leave"] = end
    for p in people.values():  # 퇴장 후 다시 들어와 아직 있으면 '참여 중'이 우선
        if p["still_in"] or p["past_midnight"]:
            p["last_leave"] = None
    return sorted(people.values(), key=lambda p: p["first"])


def format_minutes(seconds):
    minutes = int(seconds // 60)
    return f"{minutes // 60}시간 {minutes % 60}분" if minutes >= 60 else f"{minutes}분"


# ───────────────────────── 출석 기준 ─────────────────────────
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")
# ───────────────────────── 기능 켜기/끄기 ─────────────────────────
FEATURES = {
    "체크": "!체크, !체크시작 — 체크 메시지에 이모지 안 누른 사람 확인",
    "출석부": "음성 채널 입장·퇴장 기록, !출석부, 체크 메시지로 출석 인정",
    "자동알림": "지각 기준 시각에 '아직 안 온 사람' 을 채널에 자동으로 올림",
    "통계": "!출석통계, !휴강, !보강 — 기간 출석률",
    "참가자": "!참가자 — 지금 음성 채널에 있는 사람",
}
DEFAULT_FEATURES = {"체크": True, "출석부": False, "자동알림": False, "통계": False, "참가자": False}
NEEDS_ATTENDANCE = ("자동알림", "통계")  # 출석 기록이 있어야 동작하는 기능

DEFAULT_SETTINGS = {"start": None, "late": 10, "min": 0, "roster_role": None,
                    "skip_weekends": True, "skip_holidays": True, "off_days": [], "extra_days": [],
                    "notify_channel": None, "last_notice": None}
# start: 수업 시작 시각 "09:00" (없으면 지각 판정 안 함)
# late: 시작 후 몇 분까지 출석으로 볼지 (넘으면 지각)
# min: 음성 채널에 최소 몇 분 있어야 출석인지 (0 이면 들어오기만 하면 출석)
# roster_role: 수강생 명단 역할 ID (이 역할인데 안 들어온 사람은 결석)
# skip_weekends / skip_holidays: 토·일요일 / 공휴일을 수업일에서 뺄지
# off_days: 휴강일 목록 ["2026-12-24", ...]
# extra_days: 보강일 목록 — 주말·공휴일이라도 수업일로 셈
# notify_channel: 지각 기준 시각에 '아직 안 온 사람' 을 올릴 채널 ID
# last_notice: 마지막으로 알림을 올린 날짜 (하루에 한 번만 올리려고)


def load_settings(guild_id):
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    saved = data.get(str(guild_id)) or {}
    settings = {**DEFAULT_SETTINGS, **saved}
    settings["features"] = {**DEFAULT_FEATURES, **(saved.get("features") or {})}
    return settings


def feature_on(guild_id, name):
    return bool(load_settings(guild_id)["features"].get(name))


async def feature_off(ctx, name):
    """기능이 꺼져 있으면 안내하고 True"""
    if feature_on(ctx.guild.id, name):
        return False
    await ctx.send(f"'{name}' 기능은 꺼져 있어요. 권한이 있는 사람이 `!기능 켜기 {name}` 명령어로 켤 수 있어요.")
    return True


def save_settings(guild_id, settings):
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data[str(guild_id)] = settings
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SETTINGS_PATH)


def parse_clock(text):
    """'9:00', '09:10', '9시', '9시 10분', '오후 2시', '14:30' → 'HH:MM'. 알 수 없으면 None."""
    nums = [int(x) for x in re.findall(r"\d+", text or "")]
    if not nums or len(nums) > 2:
        return None
    hour, minute = nums[0], (nums[1] if len(nums) == 2 else 0)
    if "오후" in text and hour < 12:
        hour += 12
    if "오전" in text and hour == 12:
        hour = 0
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return f"{hour:02d}:{minute:02d}"


def check_times(rows, date):
    """그날 체크 메시지에 반응한 기록: {사용자ID: (첫 체크 시각, 이름)}"""
    result = {}
    for r in rows:
        if r["구분"] == CHECK and r["날짜"] == date:
            t = datetime.strptime(f"{r['날짜']} {r['시간']}", "%Y-%m-%d %H:%M:%S")
            if r["사용자ID"] not in result or t < result[r["사용자ID"]][0]:
                result[r["사용자ID"]] = (t, r["이름"])
    return result


def day_report(rows, date, settings, roster=None, now=None):
    """그날 사람별 출석 상태를 정한다.

    rows: 기록(입장/퇴장/체크), roster: 수강생 명단 {사용자ID: 이름} (없으면 결석 판정 안 함)
    상태: 출석 / 지각 / 결석,  방법: 음성 / 체크
    """
    now = now or datetime.now()
    voice = {p["user"]: p for p in summarize_attendance(rows, date, now)}
    checks = check_times(rows, date)
    start = None
    if settings.get("start"):
        start = datetime.strptime(f"{date} {settings['start']}", "%Y-%m-%d %H:%M")
    late_after = start + timedelta(minutes=int(settings.get("late") or 0)) if start else None
    min_seconds = int(settings.get("min") or 0) * 60

    users = list(voice) + [u for u in checks if u not in voice]
    users += [u for u in (roster or {}) if u not in voice and u not in checks]
    report = []
    for uid in users:
        v, c = voice.get(uid), checks.get(uid)
        name = (v or {}).get("name") or (c[1] if c else None) or (roster or {}).get(uid, uid)
        if roster and uid in roster:
            name = roster[uid]  # 지금 서버 닉네임으로
        seconds = v["seconds"] if v else 0
        by_voice = v is not None and seconds >= min_seconds
        entry = {"user": uid, "name": name, "voice": v, "check": c[0] if c else None,
                 "seconds": seconds, "in_roster": bool(roster and uid in roster)}
        if by_voice or c:
            arrivals = []
            if by_voice and not v["from_yesterday"]:
                arrivals.append(v["first"])
            if c:
                arrivals.append(c[0])
            arrival = min(arrivals) if arrivals else None  # 전날부터 있던 사람은 지각 아님
            late = bool(late_after and arrival and arrival > late_after)
            entry.update(status="지각" if late else "출석", how="음성" if by_voice else "체크",
                         arrival=arrival)
        else:
            entry.update(status="결석", how=None, arrival=None)
        report.append(entry)
    order = {"출석": 0, "지각": 1, "결석": 2}
    report.sort(key=lambda e: (order[e["status"]], e["arrival"] or datetime.max, e["name"]))
    return report


def roster_members(guild, settings):
    """명단 역할을 가진 사람들 {사용자ID: 닉네임}. 역할을 안 정했으면 None."""
    role = guild.get_role(int(settings["roster_role"])) if settings.get("roster_role") else None
    if role is None:
        return None
    return {str(m.id): m.display_name for m in role.members if not m.bot}


_holiday_cache = {}


def holiday_name(date):
    """그날이 한국 공휴일이면 이름, 아니면 None"""
    if _holidays is None:
        return None
    year = int(date[:4])
    if year not in _holiday_cache:
        try:
            _holiday_cache[year] = _holidays.country_holidays("KR", years=year)
        except Exception:
            _holiday_cache[year] = {}
    return _holiday_cache[year].get(datetime.strptime(date, "%Y-%m-%d").date())


def day_off_reason(date, settings):
    """수업일에서 빼는 날이면 이유(토요일/일요일/공휴일 이름/휴강), 아니면 None"""
    if date in (settings.get("off_days") or []):
        return "휴강"
    if date in (settings.get("extra_days") or []):
        return None  # 보강일은 주말·공휴일이라도 수업일
    weekday = datetime.strptime(date, "%Y-%m-%d").weekday()
    if settings.get("skip_weekends", True) and weekday >= 5:
        return "토요일" if weekday == 5 else "일요일"
    if settings.get("skip_holidays", True):
        name = holiday_name(date)
        if name:
            return f"공휴일({name})"
    return None


async def reacted_user_ids(message):
    """메시지에 어떤 이모지든 반응한 사람 ID (최신 상태로 다시 읽음)"""
    message = await message.channel.fetch_message(message.id)
    ids = set()
    for reaction in message.reactions:
        async for user in reaction.users():
            ids.add(user.id)
    return ids


NOTICE_WINDOW_MINUTES = 30  # 봇이 지각 기준 시각에 꺼져 있었으면, 이 시간 안에 켜졌을 때만 늦게라도 올림


def late_notice_text(guild, settings, rows, now):
    """지각 기준 시각 알림 문장. 지금 올릴 때가 아니면 None."""
    if not (settings.get("start") and settings.get("roster_role") and settings.get("notify_channel")):
        return None
    today = now.strftime("%Y-%m-%d")
    if settings.get("last_notice") == today or day_off_reason(today, settings):
        return None  # 오늘 이미 올렸거나, 주말·공휴일·휴강일
    cutoff = datetime.strptime(f"{today} {settings['start']}", "%Y-%m-%d %H:%M") \
        + timedelta(minutes=int(settings.get("late") or 0))
    if not (cutoff <= now < cutoff + timedelta(minutes=NOTICE_WINDOW_MINUTES)):
        return None
    roster = roster_members(guild, settings)
    if roster is None:
        return None
    came = {r["사용자ID"] for r in rows if r["날짜"] == today and r["구분"] in (JOIN, CHECK)}
    came |= {str(m.id) for c in voice_channels_of(guild) for m in c.members}
    absent = [name for uid, name in roster.items() if uid not in came]
    head = f"⏰ {cutoff:%H:%M} 지각 기준 시각이에요."
    if not absent:
        return head + f"\n🎉 명단 {len(roster)}명 모두 왔어요!"
    return (head + f"\n❌ 아직 안 온 사람 ({len(absent)}/{len(roster)}명, 음성 채널에도 없고 체크도 안 함):\n"
            + "\n".join(f"- {show(n)}" for n in absent)
            + "\n(지금 들어오거나 체크하면 '지각' 으로 기록돼요)")


@tasks.loop(seconds=60)
async def late_watch():
    """1분마다 확인해서, 지각 기준 시각이 되면 '아직 안 온 사람' 을 알림 채널에 올린다."""
    now = datetime.now()
    for guild in bot.guilds:
        try:
            settings = load_settings(guild.id)
            if not settings.get("notify_channel") or not settings["features"].get("자동알림") \
                    or not settings["features"].get("출석부"):
                continue
            text = late_notice_text(guild, settings, read_attendance(guild.id), now)
            if text is None:
                continue
            channel = guild.get_channel(int(settings["notify_channel"]))
            if channel is None:
                continue
            settings["last_notice"] = now.strftime("%Y-%m-%d")
            save_settings(guild.id, settings)  # 먼저 저장 → 실패해도 같은 알림이 두 번 가지 않게
            await send_long(channel, text)
        except Exception:
            traceback.print_exc()  # 한 서버에서 오류가 나도 다른 서버·다음 분은 계속


def class_days(rows, first, last, settings=None):
    """기간 안의 수업일 = 누군가 음성 채널에 들어오거나 체크한 날 중, 주말·공휴일·휴강일이 아닌 날
    돌려주는 값: (수업일 목록, 빠진 날 {날짜: 이유})"""
    settings = settings or DEFAULT_SETTINGS
    days, skipped = [], {}
    for date in sorted({r["날짜"] for r in rows
                        if r["구분"] in (JOIN, CHECK) and first <= r["날짜"] <= last}):
        reason = day_off_reason(date, settings)
        if reason:
            skipped[date] = reason
        else:
            days.append(date)
    return days, skipped


def period_stats(rows, days, settings, roster=None, now=None):
    """기간 통계: {사용자ID: {"name", "출석", "지각", "결석", "seconds"}}"""
    stats = {}
    for day in days:
        seen = set()
        for e in day_report(rows, day, settings, roster, now):
            s = stats.setdefault(e["user"], {"name": e["name"], "출석": 0, "지각": 0, "결석": 0, "seconds": 0})
            s["name"] = e["name"]
            s[e["status"]] += 1
            s["seconds"] += e["seconds"]
            seen.add(e["user"])
        for uid, s in stats.items():  # 그날 기록이 아예 없는 사람(명단 밖)은 결석
            if uid not in seen:
                s["결석"] += 1
    for uid, s in stats.items():  # 처음 나타나기 전 날짜도 결석으로 세기
        s["결석"] = len(days) - s["출석"] - s["지각"]
    return stats


@bot.event
async def on_ready():
    print(f"로그인 완료: {bot.user}")
    # 봇이 꺼져 있던(또는 연결이 끊겼던) 사이에 나간 사람은 퇴장, 들어온 사람은 입장 처리
    present = {}
    for guild in bot.guilds:
        for channel in voice_channels_of(guild):
            for member in channel.members:
                if not member.bot:
                    key = (str(guild.id), str(member.id), str(channel.id))
                    present[key] = (member.display_name, channel.name)
    flush_pending()
    try:
        enabled = {str(g.id) for g in bot.guilds if feature_on(g.id, "출석부")}
        reconcile_attendance(present, last_seen=load_last_seen(), guild_ids=enabled)
    except OSError:
        print("attendance.csv 를 읽지 못해 이번에는 입장/퇴장 맞추기를 건너뜁니다. (엑셀을 닫아 주세요)")
    save_last_seen()
    if not heartbeat.is_running():
        heartbeat.start()
    if not late_watch.is_running():
        late_watch.start()


@bot.event
async def on_message(message):
    if message.guild is None:
        return  # DM(개인 메시지)은 받지 않음 — 서버 채널에서만 동작
    await bot.process_commands(message)


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return  # 없는 명령어(!ㅋㅋ 같은 것)는 조용히 무시
    if ctx.command and ctx.command.has_error_handler():
        return  # 명령어별 처리기가 따로 있음
    traceback.print_exception(type(error), error, error.__traceback__)


_check_message_ids = {}  # 메시지ID -> 봇이 올린 체크 메시지인지 (매번 디스코드에 묻지 않게)


@bot.event
async def on_raw_reaction_add(payload):
    """체크 메시지에 이모지를 누르면 '체크' 로 기록 → 음성 채널에 없어도 그날 출석 인정"""
    if payload.guild_id is None or payload.member is None or payload.member.bot:
        return
    if not feature_on(payload.guild_id, "출석부"):
        return  # 출석부 기능이 꺼져 있으면 기록하지 않음
    is_check = _check_message_ids.get(payload.message_id)
    if is_check is None:
        channel = bot.get_channel(payload.channel_id)
        if channel is None:
            return
        try:
            message = await channel.fetch_message(payload.message_id)
        except discord.HTTPException:
            return
        is_check = message.author == bot.user and message.content.startswith(CHECK_START_MARK)
        _check_message_ids[payload.message_id] = is_check
    if not is_check:
        return
    channel = bot.get_channel(payload.channel_id)
    write_row(datetime.now(), CHECK, payload.member.display_name, payload.member.id,
              getattr(channel, "name", "체크"), payload.channel_id, payload.guild_id)


@bot.event
async def on_voice_state_update(member, before, after):
    old, new = tracked_channel(before.channel), tracked_channel(after.channel)
    if member.bot or old == new:
        return  # 봇이거나, 마이크 음소거 같은 상태 변경이면 무시
    if not feature_on(member.guild.id, "출석부"):
        return  # 출석부 기능이 꺼져 있으면 기록하지 않음
    if old is not None:
        log_attendance(LEAVE, member, old)   # 잠수 채널로 옮겨지면 퇴장으로 처리
    if new is not None:
        log_attendance(JOIN, member, new)


async def build_report(target, voice_channel):
    """target 메시지에 반응하지 않은 음성 채널 인원을 정리한 문장을 만든다."""
    checked_ids = await reacted_user_ids(target)

    # 음성 채널 인원 중 반응 안 한 사람 (봇은 제외)
    members = [m for m in voice_channel.members if not m.bot]
    not_checked = [m for m in members if m.id not in checked_ids]

    total = len(members)
    done = total - len(not_checked)
    room = show(voice_channel.name)
    if not members:
        return f"**{room}** 에 사람이 없어요."
    if not not_checked:
        return f"🎉 {room} 전원 체크 완료! ({done}/{total})"
    names = "\n".join(f"- {show(m.display_name)}" for m in not_checked)
    return f"**{room}** 체크 현황 ({done}/{total})\n체크 안 한 사람:\n{names}"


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
    if await deny_if_no_access(ctx):
        return
    if await feature_off(ctx, "체크"):
        return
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
    await send_long(ctx, report, reply_to=target)


@bot.command(name="체크시작")
async def check_start(ctx, minutes: int = DEFAULT_MINUTES):
    if await deny_if_no_access(ctx):
        return
    if await feature_off(ctx, "체크"):
        return
    if ctx.author.voice is None:
        await ctx.send("먼저 음성 채널에 들어가 있어야 해요.")
        return
    if not 1 <= minutes <= MAX_MINUTES:
        await ctx.send(f"시간은 1~{MAX_MINUTES}분 사이로 입력해 주세요. 예) `!체크시작 3`")
        return
    voice_channel = ctx.author.voice.channel

    target = await ctx.send(
        f"📢 **{show(voice_channel.name)}** 체크해 주세요! 아무 이모지로 반응하면 돼요.\n"
        f"⏰ {minutes}분 뒤에 반응 안 한 사람을 알려드릴게요."
    )
    _check_message_ids[target.id] = True
    try:
        await target.add_reaction("✅")  # 누르기 쉽게 미리 달아 둠 (봇은 집계에서 제외)
    except discord.Forbidden:
        pass  # '반응 추가' 권한이 없으면 그냥 넘어감

    await asyncio.sleep(minutes * 60)

    try:
        report = await build_report(target, voice_channel)
        await send_long(ctx, f"⏰ {minutes}분 지났어요!\n{report}", reply_to=target)
    except discord.NotFound:
        # 기다리는 동안 체크 메시지가 삭제된 경우
        await ctx.send(f"⚠️ 체크 메시지가 삭제되어서 결과를 알려드릴 수 없어요. 다시 `!체크시작 {minutes}` 를 입력해 주세요.")


# ───────────────────────── 출석부 권한 ─────────────────────────
ACCESS_PATH = os.path.join(BASE_DIR, "access.json")  # {서버ID: {"users": [...], "roles": [...]}}


def load_access():
    try:
        with open(ACCESS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_access(data):
    tmp = ACCESS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ACCESS_PATH)  # 저장 도중 꺼져도 파일이 깨지지 않게


def guild_access(data, guild_id):
    g = data.setdefault(str(guild_id), {})
    g.setdefault("users", [])
    g.setdefault("roles", [])
    return g


def is_server_manager(member):
    perms = member.guild_permissions
    return perms.administrator or perms.manage_guild


def has_attendance_access(member):
    """'서버 관리' 권한이 있거나, 본인 또는 본인의 역할이 권한을 받았으면 True"""
    if is_server_manager(member):
        return True
    g = load_access().get(str(member.guild.id), {})
    if str(member.id) in g.get("users", []):
        return True
    return any(str(role.id) in g.get("roles", []) for role in member.roles)


async def deny_if_no_access(ctx):
    if has_attendance_access(ctx.author):
        return False
    await ctx.send("이 명령어는 '서버 관리' 권한이 있는 사람이나 권한을 받은 사람만 쓸 수 있어요. 권한이 있는 사람에게 `!권한추가` 를 부탁하세요.")
    return True


Target = Union[discord.Member, discord.Role]


@bot.command(name="권한추가")
async def access_add(ctx, *, target: Target):
    if await deny_if_no_access(ctx):
        return
    data = load_access()
    g = guild_access(data, ctx.guild.id)
    kind = "roles" if isinstance(target, discord.Role) else "users"
    label = f"역할 {show(target.name)}" if kind == "roles" else show(target.display_name)
    if kind == "users" and is_server_manager(target):
        await ctx.send(f"{label} 님은 '서버 관리' 권한이 있어서 이미 출석부를 볼 수 있어요.")
        return
    if str(target.id) in g[kind]:
        await ctx.send(f"{label} 은(는) 이미 출석부 권한이 있어요.")
        return
    g[kind].append(str(target.id))
    save_access(data)
    await ctx.send(f"✅ {label} 에게 출석부 권한을 줬어요.")


@bot.command(name="권한삭제")
async def access_remove(ctx, *, target: Target):
    if await deny_if_no_access(ctx):
        return
    data = load_access()
    g = guild_access(data, ctx.guild.id)
    kind = "roles" if isinstance(target, discord.Role) else "users"
    label = f"역할 {show(target.name)}" if kind == "roles" else show(target.display_name)
    if str(target.id) not in g[kind]:
        extra = " ('서버 관리' 권한이 있는 사람은 뺄 수 없어요)" if kind == "users" and is_server_manager(target) else ""
        await ctx.send(f"{label} 은(는) 받은 출석부 권한이 없어요.{extra}")
        return
    g[kind].remove(str(target.id))
    save_access(data)
    await ctx.send(f"🗑️ {label} 의 출석부 권한을 뺐어요.")


@bot.command(name="권한목록")
async def access_list(ctx):
    if await deny_if_no_access(ctx):
        return
    g = load_access().get(str(ctx.guild.id), {})
    lines = ["🔑 출석부 권한", "- '서버 관리' 권한이 있는 사람: 항상 가능"]
    for uid in g.get("users", []):
        m = ctx.guild.get_member(int(uid))
        lines.append(f"- {show(m.display_name) if m else f'(서버에 없는 사람 {uid})'}")
    for rid in g.get("roles", []):
        r = ctx.guild.get_role(int(rid))
        lines.append(f"- 역할 {show(r.name) if r else f'(지워진 역할 {rid})'}")
    if not g.get("users") and not g.get("roles"):
        lines.append("- 따로 권한을 받은 사람은 없어요. `!권한추가 @이름` 으로 줄 수 있어요.")
    await send_long(ctx, "\n".join(lines))


@access_add.error
@access_remove.error
async def access_error(ctx, error):
    if isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument, commands.BadUnionArgument)):
        await ctx.send("권한을 줄 사람이나 역할을 정확히 적어 주세요. 예) `!권한추가 @이우진`, `!권한추가 @선생님`")
    else:
        raise error


def present_members(guild):
    return [(m, c) for c in voice_channels_of(guild) for m in c.members if not m.bot]


@bot.command(name="기능")
async def features_cmd(ctx, action: str = None, *, names: str = None):
    if await deny_if_no_access(ctx):
        return
    settings = load_settings(ctx.guild.id)
    feats = settings["features"]
    if action is None:
        lines = ["⚙️ 기능 켜기/끄기 (원하는 기능만 켜서 쓰세요)"]
        for name, desc in FEATURES.items():
            lines.append(f"{'✅ 켜짐' if feats.get(name) else '⬜ 꺼짐'}  **{name}** — {desc}")
        lines += ["", "켜기: `!기능 켜기 출석부` · 끄기: `!기능 끄기 출석부` · 여러 개: `!기능 켜기 출석부 통계` · 전부: `!기능 켜기 전부`",
                  "ℹ️ `!기능`, `!출석기준`, 권한 명령어는 항상 쓸 수 있어요."]
        await send_long(ctx, "\n".join(lines))
        return
    turn_on = action.startswith("켜")
    if not (turn_on or action.startswith("끄") or action.startswith("꺼")):
        await ctx.send("`!기능 켜기 이름` 또는 `!기능 끄기 이름` 으로 적어 주세요. `!기능` 만 치면 목록이 나와요.")
        return
    wanted = list(FEATURES) if (names or "").strip() in ("전부", "모두", "다") else \
        [n for n in re.split(r"[\s,]+", (names or "").strip()) if n]
    unknown = [n for n in wanted if n not in FEATURES]
    if not wanted or unknown:
        await ctx.send(f"기능 이름을 확인해 주세요{(': ' + ', '.join(unknown)) if unknown else ''}. "
                       f"가능한 이름: {', '.join(FEATURES)}")
        return
    notes = []
    was_attendance = feats.get("출석부")
    for n in wanted:
        feats[n] = turn_on
    if turn_on and any(n in NEEDS_ATTENDANCE for n in wanted) and not was_attendance and "출석부" not in wanted:
        feats["출석부"] = True
        notes.append("자동알림·통계는 출석 기록이 필요해서 '출석부' 도 같이 켰어요.")
    if not turn_on and "출석부" in wanted:
        for n in NEEDS_ATTENDANCE:
            if feats.get(n):
                feats[n] = False
                notes.append(f"'{n}' 기능은 출석 기록이 필요해서 같이 껐어요.")
    settings["features"] = feats
    save_settings(ctx.guild.id, settings)

    # 출석부를 켜고 끌 때 지금 음성 채널에 있는 사람의 입장/퇴장을 맞춰 둠
    now = datetime.now()
    if not was_attendance and feats.get("출석부"):
        for m, c in present_members(ctx.guild):
            log_attendance(JOIN, m, c, now)
        notes.append("지금부터 음성 채널 입장·퇴장을 기록해요. (지금 들어와 있는 사람은 지금 입장으로 기록)")
    elif was_attendance and not feats.get("출석부"):
        for m, c in present_members(ctx.guild):
            log_attendance(LEAVE, m, c, now)
        notes.append("이제 입장·퇴장을 기록하지 않아요. (지금까지의 기록은 그대로 남아 있어요)")
    if turn_on and feats.get("자동알림"):
        if not (settings.get("start") and settings.get("roster_role") and settings.get("notify_channel")):
            notes.append("자동알림은 `!출석기준` 에서 시작 시각·명단·알림 채널을 정해야 동작해요.")
    state = "켰어요" if turn_on else "껐어요"
    await ctx.send(f"✅ {', '.join(wanted)} 기능을 {state}." + ("\n" + "\n".join("ℹ️ " + x for x in notes) if notes else ""))


@bot.command(name="출석부")
async def attendance(ctx, *, date_text: str = None):
    if await deny_if_no_access(ctx):
        return
    if await feature_off(ctx, "출석부"):
        return
    date = parse_date(date_text)
    if date is None:
        await ctx.send("날짜를 알아보지 못했어요. 예) `!출석부 12-9`, `!출석부 2026.12.9`, `!출석부 12월 9일`, `!출석부 어제`")
        return

    channel = ctx.author.voice.channel if ctx.author.voice else None
    try:
        rows = read_attendance(ctx.guild.id, channel.id if channel else None)
    except OSError:
        await ctx.send("attendance.csv 파일을 읽을 수 없어요. 엑셀 등으로 열려 있다면 닫고 다시 입력해 주세요.")
        return
    where = f"**{show(channel.name)}**" if channel else "**모든 음성 채널**"
    settings = load_settings(ctx.guild.id)
    report = day_report(rows, date, settings, roster_members(ctx.guild, settings))
    if not report:
        await ctx.send(f"{date} {where} 출석 기록이 없어요.")
        return

    count = {k: sum(e["status"] == k for e in report) for k in ("출석", "지각", "결석")}
    off = day_off_reason(date, settings)
    lines = [f"📋 {date} {where} 출석부 — 출석 {count['출석']} · 지각 {count['지각']} · 결석 {count['결석']}"]
    for i, e in enumerate(report, 1):
        v = e["voice"]
        if e["how"] == "체크":
            detail = f"{e['check']:%H:%M} 체크로 출석"
        elif v:
            if v["still_in"]:
                leave = "참여 중"
            elif v["past_midnight"]:
                leave = "자정 이후까지"
            else:
                leave = f"{v['last_leave']:%H:%M} 퇴장"
            enter = "전날부터" if v["from_yesterday"] else f"{v['first']:%H:%M} 입장"
            detail = f"{enter}, {leave} (총 {format_minutes(e['seconds'])})"
            if e["status"] == "결석":
                detail += f" — 최소 {settings['min']}분 미만"
            if channel is None:
                detail += f" [{', '.join(show(c) for c in v['channels'])}]"
        else:
            detail = "들어오지 않음"
        mark = {"출석": "✅", "지각": "⏰", "결석": "❌"}[e["status"]]
        lines.append(f"{i}. {mark} {show(e['name'])} — {e['status']} · {detail}")

    if off:
        lines.append(f"🚫 이날은 {off}이라 `!출석통계` 의 수업일에서 빠져요.")
    if not settings.get("start") or not settings.get("roster_role"):
        missing = []
        if not settings.get("start"):
            missing.append("수업 시작 시각(지각 판정)")
        if not settings.get("roster_role"):
            missing.append("수강생 명단(결석 판정)")
        lines.append(f"ℹ️ {', '.join(missing)}이 정해지지 않았어요. `!출석기준` 으로 정할 수 있어요.")
    await send_long(ctx, "\n".join(lines))


@bot.command(name="출석기준")
async def criteria(ctx, item: str = None, *, value: str = None):
    if await deny_if_no_access(ctx):
        return
    settings = load_settings(ctx.guild.id)
    none_words = ("없음", "해제", "끄기", "0")
    if item is None:
        role = ctx.guild.get_role(int(settings["roster_role"])) if settings.get("roster_role") else None
        notify = ctx.guild.get_channel(int(settings["notify_channel"])) if settings.get("notify_channel") else None
        notify_text = f"#{show(notify.name)}" if notify else "정하지 않음 (자동 알림 안 함)"
        if notify and not (settings.get("start") and role):
            notify_text += " — 시작 시각과 명단도 정해야 알림이 가요"
        await send_long(ctx, "\n".join([
            "📏 출석 기준",
            f"- 수업 시작 시각: {settings['start'] or '정하지 않음 (지각 판정 안 함)'}",
            f"- 지각 기준: 시작 후 {settings['late']}분이 지나서 오면 지각",
            f"- 최소 참여 시간: {str(settings['min']) + '분' if settings['min'] else '없음 (들어오기만 하면 출석)'}",
            f"- 수강생 명단 역할: {('@' + show(role.name)) if role else '정하지 않음 (결석 판정 안 함)'}",
            f"- 지각 기준 시각 알림 채널: {notify_text}",
            f"- 토·일요일: {'수업일에서 뺌' if settings.get('skip_weekends', True) else '수업일에 포함'}",
            f"- 공휴일: {'수업일에서 뺌' if settings.get('skip_holidays', True) else '수업일에 포함'}"
            + ("" if _holidays else " (공휴일 정보를 못 불러옴 — setup.bat 다시 실행)"),
            f"- 휴강일 {len(settings.get('off_days') or [])}일 · 보강일 {len(settings.get('extra_days') or [])}일 (`!휴강목록` 으로 확인)",
            "- 체크 메시지에 이모지를 누르면 음성 채널에 없어도 출석으로 인정",
            "",
            "바꾸기: `!출석기준 시작 9:00` · `!출석기준 지각 10` · `!출석기준 최소 30` · `!출석기준 명단 @수강생`",
            "주말·공휴일: `!출석기준 주말 포함` / `!출석기준 주말 제외` · `!출석기준 공휴일 포함` / `!출석기준 공휴일 제외`",
            "자동 알림: `!출석기준 알림 #채널` (끄기: `!출석기준 알림 없음`)",
            "끄기: `!출석기준 시작 없음` · `!출석기준 명단 없음` · `!출석기준 알림 없음`",
        ]))
        return
    if value is None:
        await ctx.send("바꿀 값을 같이 적어 주세요. 예) `!출석기준 시작 9:00`")
        return
    if item == "시작":
        if value.strip() in none_words:
            settings["start"] = None
            msg = "수업 시작 시각을 지웠어요. 이제 지각 판정을 하지 않아요."
        else:
            clock = parse_clock(value)
            if clock is None:
                await ctx.send("시각을 알아보지 못했어요. 예) `!출석기준 시작 9:00`, `!출석기준 시작 오후 2시`")
                return
            settings["start"] = clock
            msg = f"수업 시작 시각을 {clock} 로 정했어요."
    elif item in ("지각", "최소"):
        nums = re.findall(r"\d+", value)
        if not nums or int(nums[0]) > 600:
            await ctx.send(f"분을 숫자로 적어 주세요. 예) `!출석기준 {item} 10`")
            return
        key = "late" if item == "지각" else "min"
        settings[key] = int(nums[0])
        msg = (f"시작 후 {nums[0]}분이 지나서 오면 지각으로 볼게요." if key == "late"
               else (f"음성 채널에 {nums[0]}분 이상 있어야 출석으로 볼게요." if int(nums[0])
                     else "최소 참여 시간을 없앴어요. 들어오기만 하면 출석이에요."))
    elif item == "명단":
        if value.strip() in none_words:
            settings["roster_role"] = None
            msg = "수강생 명단을 지웠어요. 이제 안 들어온 사람을 결석으로 표시하지 않아요."
        else:
            try:
                role = await commands.RoleConverter().convert(ctx, value.strip())
            except commands.BadArgument:
                await ctx.send("역할을 찾지 못했어요. 예) `!출석기준 명단 @수강생`")
                return
            settings["roster_role"] = str(role.id)
            msg = f"@{show(role.name)} 역할을 수강생 명단으로 정했어요. ({sum(not m.bot for m in role.members)}명)"
    elif item == "알림":
        if value.strip() in none_words:
            settings["notify_channel"] = None
            msg = "지각 기준 시각 자동 알림을 껐어요."
        else:
            try:
                target = await commands.TextChannelConverter().convert(ctx, value.strip())
            except commands.BadArgument:
                await ctx.send("채널을 찾지 못했어요. 예) `!출석기준 알림 #일반`")
                return
            settings["notify_channel"] = str(target.id)
            when = ""
            if settings.get("start"):
                cut = datetime.strptime(settings["start"], "%H:%M") + timedelta(minutes=int(settings.get("late") or 0))
                when = f" 매 수업일 {cut:%H:%M}에"
            msg = f"#{show(target.name)} 채널에{when} '아직 안 온 사람' 을 자동으로 올릴게요."
            if not settings.get("start") or not settings.get("roster_role"):
                msg += " (수업 시작 시각과 수강생 명단도 정해야 알림이 가요)"
    elif item in ("주말", "공휴일"):
        key = "skip_weekends" if item == "주말" else "skip_holidays"
        if "포함" in value:
            settings[key] = False
            msg = f"{item}도 수업일에 포함할게요."
        elif "제외" in value or "빼" in value:
            settings[key] = True
            msg = f"{item}은 수업일에서 뺄게요."
        else:
            await ctx.send(f"`!출석기준 {item} 포함` 또는 `!출석기준 {item} 제외` 로 적어 주세요.")
            return
    else:
        await ctx.send("`시작`, `지각`, `최소`, `명단`, `알림`, `주말`, `공휴일` 중에서 골라 주세요. `!출석기준` 만 치면 지금 기준을 볼 수 있어요.")
        return
    save_settings(ctx.guild.id, settings)
    await ctx.send("✅ " + msg)


def parse_dates(text):
    """'12-24 12-31', '12-24, 12-31' 처럼 여러 날짜 → ['2026-12-24', ...]. 하나라도 틀리면 None."""
    parts = [x for x in re.split(r"[\s,]+(?=\d|오늘|어제|그제)", (text or "").strip()) if x]
    dates = [parse_date(x, allow_future=True) for x in parts]
    return dates if dates and all(dates) else None


async def edit_day_list(ctx, text, key, add, example):
    """휴강일(off_days)/보강일(extra_days) 목록에 날짜를 넣거나 뺀다."""
    if await deny_if_no_access(ctx):
        return
    if await feature_off(ctx, "통계"):
        return
    dates = parse_dates(text)
    if not dates:
        await ctx.send(f"날짜를 적어 주세요. 예) `{example}`, 여러 날은 `{example} 12-31`")
        return
    settings = load_settings(ctx.guild.id)
    current = set(settings.get(key) or [])
    other = "extra_days" if key == "off_days" else "off_days"
    if add:
        changed = [d for d in dates if d not in current]
        settings[key] = sorted(current | set(dates))
        settings[other] = sorted(set(settings.get(other) or []) - set(dates))  # 휴강이면서 보강일 수는 없음
    else:
        changed = [d for d in dates if d in current]
        settings[key] = sorted(current - set(dates))
    save_settings(ctx.guild.id, settings)
    label = "휴강일" if key == "off_days" else "보강일(수업한 날)"
    if add:
        note = " — `!출석통계` 의 수업일에서 빠져요." if key == "off_days" else " — 주말·공휴일이라도 `!출석통계` 의 수업일로 세요."
        await ctx.send(f"✅ {label}로 정했어요: {', '.join(changed) if changed else '(이미 정해져 있음)'}{note}")
    else:
        await ctx.send(f"✅ {label}에서 뺐어요: {', '.join(changed)}" if changed else f"그 날짜는 {label}로 정해져 있지 않아요.")


@bot.command(name="휴강")
async def day_off(ctx, *, text: str = None):
    await edit_day_list(ctx, text, "off_days", True, "!휴강 12-24")


@bot.command(name="휴강취소")
async def day_off_cancel(ctx, *, text: str = None):
    await edit_day_list(ctx, text, "off_days", False, "!휴강취소 12-24")


@bot.command(name="보강")
async def extra_day(ctx, *, text: str = None):
    await edit_day_list(ctx, text, "extra_days", True, "!보강 12-27")


@bot.command(name="보강취소")
async def extra_day_cancel(ctx, *, text: str = None):
    await edit_day_list(ctx, text, "extra_days", False, "!보강취소 12-27")


@bot.command(name="휴강목록")
async def day_off_list(ctx):
    if await deny_if_no_access(ctx):
        return
    if await feature_off(ctx, "통계"):
        return
    settings = load_settings(ctx.guild.id)
    off, extra = settings.get("off_days") or [], settings.get("extra_days") or []
    lines = ["🗓️ 휴강일·보강일"]
    lines += [f"- 휴강 {d}" for d in off] or ["- 휴강일 없음 (`!휴강 12-24` 로 지정)"]
    lines += [f"- 보강 {d}" for d in extra] or ["- 보강일 없음 (`!보강 12-27` 로 지정)"]
    lines.append("ℹ️ 토·일요일과 공휴일(대체공휴일 포함)은 따로 정하지 않아도 자동으로 빠져요.")
    await send_long(ctx, "\n".join(lines))


@bot.command(name="출석통계")
async def stats(ctx, *, period: str = None):
    if await deny_if_no_access(ctx):
        return
    if await feature_off(ctx, "통계"):
        return
    today = datetime.now()
    parts = [x for x in re.split(r"\s*(?:~|부터|까지)\s*|\s+(?=\d)", (period or "").strip()) if x]
    if len(parts) >= 2:
        first, last = parse_date(parts[0], allow_future=True), parse_date(" ".join(parts[1:]), allow_future=True)
    elif len(parts) == 1:
        first, last = parse_date(parts[0], allow_future=True), today.strftime("%Y-%m-%d")
    else:
        first, last = today.replace(day=1).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
    if first is None or last is None:
        await ctx.send("날짜를 알아보지 못했어요. 예) `!출석통계 12-1 12-10`, `!출석통계 12-1` (오늘까지), `!출석통계` (이번 달)")
        return
    if first > last:
        first, last = last, first
    if first > today.strftime("%Y-%m-%d") and not re.search(r"\d{4}", period or ""):
        # 연도 없이 쓴 기간이 통째로 미래면 작년 기간으로 (예: 1월에 '!출석통계 12-1 12-31')
        first = f"{int(first[:4]) - 1}{first[4:]}"
        last = f"{int(last[:4]) - 1}{last[4:]}"
    try:
        rows = read_attendance(ctx.guild.id)
    except OSError:
        await ctx.send("attendance.csv 파일을 읽을 수 없어요. 엑셀 등으로 열려 있다면 닫고 다시 입력해 주세요.")
        return
    settings = load_settings(ctx.guild.id)
    days, skipped = class_days(rows, first, last, settings)
    if not days:
        await ctx.send(f"{first} ~ {last} 사이에 수업 기록이 없어요." + (f" (주말·공휴일·휴강일 {len(skipped)}일 제외)" if skipped else ""))
        return
    result = period_stats(rows, days, settings, roster_members(ctx.guild, settings))
    ranked = sorted(result.values(), key=lambda s: (-(s["출석"] + s["지각"]), s["결석"], s["name"]))
    lines = [f"📊 {first} ~ {last} 출석 통계 (수업 {len(days)}일)"]
    for i, s in enumerate(ranked, 1):
        rate = round((s["출석"] + s["지각"]) / len(days) * 100)
        lines.append(f"{i}. {show(s['name'])} — 출석률 {rate}% · 출석 {s['출석']} · 지각 {s['지각']} · "
                     f"결석 {s['결석']} · 총 {format_minutes(s['seconds'])}")
    if skipped:
        lines.append("🚫 제외한 날: " + ", ".join(f"{d[5:]} {why}" for d, why in skipped.items()))
    lines.append("ℹ️ 수업일 = 누군가 음성 채널에 들어오거나 체크한 날 (토·일·공휴일·휴강일 제외). 출석률은 지각도 출석으로 셉니다.")
    await send_long(ctx, "\n".join(lines))


@bot.command(name="참가자")
async def participants(ctx):
    if await feature_off(ctx, "참가자"):
        return
    if ctx.author.voice:
        channels = [ctx.author.voice.channel]
    else:
        channels = voice_channels_of(ctx.guild)

    lines = []
    total = 0
    for channel in channels:
        members = [m for m in channel.members if not m.bot]
        if not members:
            continue
        total += len(members)
        lines.append(f"🔊 **{show(channel.name)}** ({len(members)}명)")
        lines.extend(f"{i}. {show(m.display_name)}" for i, m in enumerate(members, 1))

    if not lines:
        where = f"**{show(channels[0].name)}**" if ctx.author.voice else "음성 채널"
        await ctx.send(f"지금 {where} 에 들어와 있는 사람이 없어요.")
        return
    header = f"👥 지금 참가 중인 사람 ({total}명)"
    await send_long(ctx, "\n".join([header] + lines))


@check.error
@check_start.error
async def command_error(ctx, error):
    if isinstance(error, commands.BadArgument):
        await ctx.send("숫자를 정확히 입력해 주세요. 예) `!체크시작 3`, `!체크 메시지ID`")
    elif isinstance(error, commands.CommandInvokeError) and isinstance(error.original, discord.NotFound):
        await ctx.send("메시지를 찾지 못했어요. 같은 채널의 메시지인지 확인해 주세요.")
    else:
        raise error


try:
    bot.run(TOKEN)
except discord.LoginFailure:
    print()
    print("토큰이 틀렸어요.")
    print("Developer Portal → 봇 → 토큰 초기화 로 새 토큰을 받은 뒤,")
    print(f"이 폴더의 .env 를 지우고 setup.bat 을 다시 실행하세요: {BASE_DIR}")
    sys.exit(EXIT_TOKEN_PROBLEM)
except discord.PrivilegedIntentsRequired:
    print()
    print("Developer Portal → 봇 화면에서 Server Members Intent, Message Content Intent 를 켜고 저장하세요.")
    sys.exit(EXIT_TOKEN_PROBLEM)
