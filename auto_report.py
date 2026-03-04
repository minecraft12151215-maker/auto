import discord
from discord.ext import commands, tasks
import pandas as pd
import yfinance as yf
import datetime
import asyncio
import requests
from collections import Counter
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
import os
from dotenv import load_dotenv

# 載入 .env 檔案
load_dotenv()

# ================= 絕對必填設定區 =================
TOKEN = os.getenv('DISCORD_TOKEN')

if not TOKEN:
    raise ValueError("❌ 找不到 DISCORD_TOKEN！請確認 .env 檔案或 Railway 環境變數是否已設定。")

target_channel_id = 1474765836907581471
NIGHT_REPORT_TIME = "20:00"   
# ==================================================

# ==================================================
# 🎨 終極中文字體解決方案 (自動修復損壞檔案+防崩潰版)
# ==================================================
font_path = "TaipeiSansTC.ttf"
# 改用台灣開源「台北黑體」的穩定直連網址
font_url = "https://raw.githubusercontent.com/Aetf/Taipei-Sans-TC/master/TaipeiSansTCBeta-Regular.ttf"

try:
    # 1. 檢查檔案是否損壞 (小於 1MB 絕對不是正常的 TTF 字體，代表載到錯誤網頁)
    if os.path.exists(font_path) and os.path.getsize(font_path) < 1000000:
        print("🗑️ 發現上次下載失敗的假檔案，正在清除...")
        os.remove(font_path)

    # 2. 如果沒有字體，就開始下載
    if not os.path.exists(font_path):
        print("📥 正在從開源庫下載【台北黑體】中文字體 (約 15MB)...")
        response = requests.get(font_url, timeout=30)
        response.raise_for_status() # 確保網頁回應是正常的 200 OK，不是 404
        with open(font_path, "wb") as f:
            f.write(response.content)
        print("✅ 字體下載完成！")

    # 3. 載入字體 (加入防護機制)
    if os.path.exists(font_path):
        fm.fontManager.addfont(font_path)
        font_prop = fm.FontProperties(fname=font_path)
        plt.rcParams['font.sans-serif'] = [font_prop.get_name()]
        plt.rcParams['axes.unicode_minus'] = False
        print("✅ 字體成功載入繪圖系統！")
        
except Exception as e:
    print(f"⚠️ 字體設定發生錯誤，但不影響機器人運行: {e}")

intents = discord.Intents.all()
bot = commands.Bot(command_prefix='!', intents=intents)

# ==================================================
# 🌙 台股資料庫與產業分類模組
# ==================================================
stock_names = {}
stock_industry = {} 

INDUSTRY_MAPPING = {
    "01": "水泥工業", "02": "食品工業", "03": "塑膠工業", "04": "紡織纖維",
    "05": "電機機械", "06": "電器電纜", "07": "化學工業", "08": "玻璃陶瓷",
    "09": "造紙工業", "10": "鋼鐵工業", "11": "橡膠工業", "12": "汽車工業",
    "13": "電子工業", "14": "建材營造", "15": "航運業", "16": "觀光餐旅",
    "17": "金融保險", "18": "貿易百貨", "20": "其他", "21": "化學工業",
    "22": "生技醫療", "23": "油電燃氣", "24": "半導體業", "25": "電腦及週邊",
    "26": "光電業", "27": "通信網路", "28": "電子零組件", "29": "電子通路",
    "30": "資訊服務", "31": "其他電子", "32": "文化創意", "33": "農業科技",
    "34": "電子商務", "35": "綠能環保", "36": "數位雲端", "37": "運動休閒",
    "38": "居家生活", "80": "管理股票"
}

def update_stock_database():
    global stock_names, stock_industry
    stock_names.clear(); stock_industry.clear()
    tickers = []
    exclude_prefixes = ('00', '28', '58', '60', '62', '91')
    def is_valid(code): return len(code) == 4 and not code.startswith(exclude_prefixes)

    try:
        res_l = requests.get("https://openapi.twse.com.tw/v1/opendata/t187ap03_L", timeout=10)
        if res_l.status_code == 200:
            for item in res_l.json(): 
                code = str(item.get('公司代號', ''))
                raw_ind = str(item.get('產業別', item.get('產業類別', ''))).strip()
                if code: stock_industry[code] = INDUSTRY_MAPPING.get(raw_ind, raw_ind if raw_ind else '未分類')
    except: pass

    try:
        res_o = requests.get("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O", timeout=10)
        if res_o.status_code == 200:
            for item in res_o.json(): 
                code = str(item.get('公司代號', ''))
                raw_ind = str(item.get('產業類別', item.get('產業別', item.get('Industry', '')))).strip()
                if code: stock_industry[code] = INDUSTRY_MAPPING.get(raw_ind, raw_ind if raw_ind else '未分類')
    except: pass

    try:
        res_twse = requests.get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=10)
        if res_twse.status_code == 200:
            for item in res_twse.json():
                if is_valid(item['Code']):
                    stock_names[item['Code']] = item['Name']
                    tickers.append(f"{item['Code']}.TW")
    except: pass

    try:
        res_tpex = requests.get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes", timeout=10)
        if res_tpex.status_code == 200:
            for item in res_tpex.json():
                if is_valid(item['SecuritiesCompanyCode']):
                    stock_names[item['SecuritiesCompanyCode']] = item['CompanyName']
                    tickers.append(f"{item['SecuritiesCompanyCode']}.TWO")
    except: pass

    return tickers

# ==================================================
# 🌙 核心演算法
# ==================================================
def detect_momentum(df):
    try:
        if len(df) < 60: return None
        df['MA5'] = df['Close'].rolling(5).mean()
        df['MA20'], df['MA60'] = df['Close'].rolling(20).mean(), df['Close'].rolling(60).mean()
        df['VolMA5'] = df['Volume'].rolling(5).mean()
        df['BandWidth'] = (4 * df['Close'].rolling(20).std()) / df['MA20'] * 100 
        
        today = df.iloc[-1]
        prev_day = df.iloc[-2]
        avg_vol_lots = df['VolMA5'].iloc[-1] / 1000
        denom = (df['High'] - df['Low']).replace(0, 0.01)
        df['Force'] = ((df['Close'] - df['Open']) / denom) * df['Volume']
        c5 = (df['Force'].rolling(5).sum() / df['Volume'].rolling(5).sum()).iloc[-1] * 100
        
        ma20_dist = (today['Close'] - today['MA20']) / today['MA20']
        body = today['Close'] - today['Open']
        is_red_k = body > 0
        prev_vol_ma5 = df['VolMA5'].iloc[-2]
        
        # 爆量條件
        is_vol_surge = today['Volume'] >= (prev_vol_ma5 * 1.5)
        
        pct_change = (today['Close'] - prev_day['Close']) / prev_day['Close']
        is_limit_up = pct_change >= 0.095 
        
        lower_shadow = today['Open'] - today['Low'] if is_red_k else today['Close'] - today['Low']
        upper_shadow = today['High'] - today['Close'] if is_red_k else today['High'] - today['Open']
        is_hammer = is_red_k and (lower_shadow >= 2 * body) and (lower_shadow > upper_shadow)

        if avg_vol_lots < 1000 or today['Close'] < 10: return None

        res = {
            'close': today['Close'], 'c5': c5, 'dist': ma20_dist * 100,
            'vol': int(today['Volume'] / 1000), 'bw': today['BandWidth'],
            'lower_shadow_pct': (lower_shadow / today['Close']) * 100,
            'vol_ratio': today['Volume'] / prev_vol_ma5 if prev_vol_ma5 > 0 else 0,
            'low': today['Low'], 'open': today['Open'], 'ma5': today['MA5']
        }

        # 1. 漲停鎖死且爆量
        if is_limit_up and is_vol_surge:
            res['type'] = 'limit_up'; res['stop_loss'] = res['low']; return res

        if not is_red_k: return None
        if c5 < 5.0 or today['Close'] < today['MA60'] or today['MA20'] < today['MA60']: return None

        # 🚨 探底神針強制要求爆量
        if is_hammer and is_vol_surge: 
            res['type'] = 'hammer'; res['stop_loss'] = res['low']; return res
            
        if not is_vol_surge: return None

        if -0.05 <= ma20_dist <= 0.08 and today['BandWidth'] <= 15.0: 
            res['type'] = 'sneaky'; res['stop_loss'] = res['open']; return res
        elif 0.08 < ma20_dist <= 0.20 and c5 > 15.0: 
            res['type'] = 'hot'; res['stop_loss'] = res['ma5']; return res
            
        return None
    except: return None

async def scan_entire_market(ctx_or_channel):
    msg = await ctx_or_channel.send("📡 **【AI 台股資金流向雷達掃描中】**\n正在獵捕今日強勢股與生成資金柱狀圖... (約 4~6 分鐘)")
    tickers = update_stock_database()
    results = {'sneaky': [], 'hot': [], 'hammer': [], 'limit_up': []}
    
    for i, sym in enumerate(tickers):
        try:
            df = yf.Ticker(sym).history(period="6mo")
            if not df.empty and (res := detect_momentum(df)):
                clean_id = sym.split('.')[0] 
                res.update({
                    'id': clean_id, 'name': stock_names.get(clean_id, clean_id), 
                    'link_code': sym, 'industry': stock_industry.get(clean_id, '未分類')
                })
                results[res['type']].append(res)
        except: pass
        if (i + 1) % 100 == 0:
            try: await msg.edit(content=f"🔍 掃描進度： **{i+1} / {len(tickers)}**...\n已鎖定 {sum(len(v) for v in results.values())} 檔強勢股...")
            except: pass
        await asyncio.sleep(0.01)

    results['limit_up'].sort(key=lambda x: x['vol'], reverse=True) 
    results['sneaky'].sort(key=lambda x: x['bw']) 
    results['hot'].sort(key=lambda x: x['c5'], reverse=True) 
    results['hammer'].sort(key=lambda x: x['lower_shadow_pct'], reverse=True) 
    
    try: await msg.delete() 
    except: pass
    return results

# ==================================================
# 🎨 自動產生資金流向柱狀圖
# ==================================================
def create_fund_flow_chart(all_picks):
    industry_counts = Counter([item['industry'] for item in all_picks if item['industry'] not in ['未分類', '其他']])
    top_industries = industry_counts.most_common(8) 
    
    if not top_industries:
        return None
        
    industries = [x[0] for x in top_industries]
    counts = [x[1] for x in top_industries]
    
    plt.figure(figsize=(9, 5), facecolor='#2b2d31') 
    ax = plt.axes()
    ax.set_facecolor('#2b2d31')
    
    bars = plt.bar(industries, counts, color='#3498db', edgecolor='#2980b9', width=0.6)
    
    plt.title('🌪️ 今日台股資金匯聚重心 (突破發動檔數)', fontsize=16, color='white', pad=15)
    plt.xlabel('產業別', fontsize=12, color='white')
    plt.ylabel('發動檔數', fontsize=12, color='white')
    
    ax.tick_params(colors='white', labelsize=11)
    ax.spines['bottom'].set_color('white')
    ax.spines['left'].set_color('white')
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    
    for bar in bars:
        yval = bar.get_height()
        plt.text(bar.get_x() + bar.get_width()/2, yval + 0.1, int(yval), ha='center', va='bottom', color='white', fontweight='bold', fontsize=12)

    plt.tight_layout()
    chart_path = "fund_flow_chart.png"
    plt.savefig(chart_path, dpi=120, bbox_inches='tight', facecolor=plt.gcf().get_facecolor())
    plt.close()
    
    return chart_path

# ==================================================
# 🌙 報表發送與排版
# ==================================================
async def send_night_report(channel, results):
    all_picks = results.get('hammer', []) + results.get('hot', []) + results.get('sneaky', []) + results.get('limit_up', [])
    
    chart_file = None
    chart_path = create_fund_flow_chart(all_picks)
    if chart_path and os.path.exists(chart_path):
        chart_file = discord.File(chart_path, filename="fund_flow_chart.png")

    tw_date = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).date()

    embed = discord.Embed(
        title=f"🌙 {tw_date} AI 台股資金流向與起漲雷達", 
        description="追蹤今日台股主力收盤籌碼，找出具備【族群共振】的嚴選起漲股！",
        color=0xe74c3c 
    )
    
    top_industries = Counter([item['industry'] for item in all_picks if item['industry'] not in ['未分類', '其他']]).most_common(3)
    if top_industries:
        flow_text = " ｜ ".join([f"🔥 **{ind}** ({cnt}檔)" for ind, cnt in top_industries])
    else:
        flow_text = "今日無明顯資金集中之產業族群"
        
    embed.add_field(name="🌪️【今日強勢族群排行榜】", value=f"> {flow_text}\n", inline=False)
    
    if chart_file:
        embed.set_image(url="attachment://fund_flow_chart.png")

    def make_row(item, row_type):
        link = f"https://tw.stock.yahoo.com/quote/{item['link_code']}"
        stop_str = f"防守價: ${item['stop_loss']:.1f}" 
        if row_type == 'limit_up': metric, icon = f"乖離:`{item['dist']:+.1f}%`", "⚡"
        elif row_type == 'hammer': metric, icon = f"下影線:`{item['lower_shadow_pct']:.1f}%`", "🔨"
        elif row_type == 'sneaky': metric, icon = f"壓縮:`{item['bw']:.1f}%`", "🎯"
        else: metric, icon = f"乖離:`{item['dist']:+.1f}%`", "🚀"
        return f"{icon} [`{item['id']} {item['name'][:4]}`]({link}) **${item['close']:,.2f}** `[{item['industry']}]`\n> 量:`{item['vol']:,}張 (激增 {item['vol_ratio']:.1f}倍)` | 🛡️`{stop_str}` | {metric}\n"

    def add_split_fields(embed, base_name, picks, row_type):
        if not picks:
            return 
        content = "".join([make_row(item, row_type) for item in picks])
        embed.add_field(name=base_name, value=content, inline=False)

    limit_picks = results.get('limit_up', [])[:3]
    add_split_fields(embed, "⚡【強勢漲特區】(最強 3 檔)", limit_picks, 'limit_up')

    hot_picks = results.get('hot', [])[:3]
    add_split_fields(embed, "🚀【強勢主升段】(動能最強 3 檔)", hot_picks, 'hot')
        
    sneaky_picks = results.get('sneaky', [])[:2]
    add_split_fields(embed, "🎯【VCP 底部起漲】(壓縮最極致 2 檔)", sneaky_picks, 'sneaky')

    hammer_picks = results.get('hammer', [])[:2]
    add_split_fields(embed, "🔨【探底神針區】(爆量且影線最長 2 檔)", hammer_picks, 'hammer')

    if not any([limit_picks, hammer_picks, hot_picks, sneaky_picks]):
        embed.add_field(name="⚠️ 掃描結果", value="今日大盤偏弱，無符合條件之強勢個股。", inline=False)

    if chart_file:
        await channel.send(file=chart_file, embed=embed)
    else:
        await channel.send(embed=embed)

@tasks.loop(minutes=1)
async def schedule_night():
    tw_time = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)
    now = tw_time.strftime("%H:%M")
    
    if now == NIGHT_REPORT_TIME and target_channel_id:
        channel = bot.get_channel(target_channel_id)
        if channel:
            results = await scan_entire_market(channel)
            await send_night_report(channel, results)
            await asyncio.sleep(61)

@bot.command()
async def night(ctx):
    results = await scan_entire_market(ctx)
    await send_night_report(ctx, results)

@bot.event
async def on_ready():
    print(f'🌙 防爆版夜間雷達 {bot.user} 已上線！')
    if target_channel_id and (channel := bot.get_channel(target_channel_id)):
        await channel.send(f"✅ **系統廣播**：夜間雷達(精華 10 檔版)已連線！每日 `{NIGHT_REPORT_TIME}` 發送嚴選起漲名單。")
    if not schedule_night.is_running(): schedule_night.start()

bot.run(TOKEN)
