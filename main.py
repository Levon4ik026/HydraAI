import sys, csv, subprocess, urllib.request, json, uuid
from pathlib import Path
from datetime import datetime, timezone, timedelta
from PySide6.QtCore import Qt, QTimer, QProcess, QProcessEnvironment
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QStackedWidget, QTextEdit, QGridLayout, QMessageBox,
    QSizePolicy, QTabWidget, QInputDialog, QLineEdit, QSpinBox
)
from hydra_demo.v7_dependencies import load as load_v7_dependencies

load_v7_dependencies()

from hydra_data_quality import load_and_check, completed_window_ready, LIVE_CONTEXT_MINUTES
from hydra_demo.offline_quality import load_and_check as load_offline_archive
from hydra_demo.process_lock import process_lock
from hydra_demo.v7 import evaluate, candidates
from hydra_strategy_core import analyze_candles
from hydra_demo.engine import Candle as DemoCandle

if getattr(sys, "frozen", False):
    BASE = Path(sys.executable).resolve().parents[1]
else:
    BASE = Path(__file__).resolve().parent
DATA = BASE / 'observer_data' / 'v7_live' / 'eurusd_guest_candles.csv'
AI_LOG = BASE / 'observer_data' / 'ai_analysis_log.txt'

DARK = '#0b1018'
PANEL = '#121b28'
PANEL2 = '#172333'
BORDER = '#26364a'
TEXT = '#e8eef7'
MUTED = '#91a1b5'
CYAN = '#54d6e8'
GREEN = '#45d69a'
RED = '#ff6b78'
AMBER = '#f2bd62'

class CandleChart(QWidget):
    def __init__(self):
        super().__init__(); self.setMinimumHeight(300)
        self.candles=[]
    def set_candles(self, candles, live_candle=None):
        self.candles = list(candles[-200:])
        if live_candle is not None:
            if not self.candles or live_candle["time"] > self.candles[-1]["time"]:
                self.candles.append(live_candle)
            elif live_candle["time"] == self.candles[-1]["time"]:
                self.candles[-1] = live_candle
        self.candles = self.candles[-200:]
        self.update()
    def paintEvent(self, event):
        p=QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor('#0e1621'))
        r=self.rect().adjusted(48,18,16,28)
        p.setPen(QPen(QColor('#1e2a39'),1,Qt.PenStyle.DashLine))
        for i in range(5):
            y=r.top()+i*r.height()/4; p.drawLine(r.left(),int(y),r.right(),int(y))
        if len(self.candles)<2:
            p.setPen(QColor(MUTED)); p.drawText(r,Qt.AlignmentFlag.AlignCenter,'Ожидаю проверенные свечи EUR/USD'); return
        lo=min(float(c['low']) for c in self.candles); hi=max(float(c['high']) for c in self.candles)
        if hi<=lo: hi=lo+0.0001
        pad=(hi-lo)*0.08; lo-=pad; hi+=pad
        p.setFont(QFont('Segoe UI',8)); p.setPen(QColor(MUTED))
        for i in range(5):
            val=hi-(hi-lo)*i/4; y=r.top()+r.height()*i/4
            p.drawText(2,int(y-7),42,15,Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,f'{val:.5f}')
        n=len(self.candles); step=r.width()/n; body=max(3,min(10,step*.58))
        for i,c in enumerate(self.candles):
            x=r.left()+step*(i+.5)
            y=lambda v: r.bottom()-(float(v)-lo)/(hi-lo)*r.height()
            up=float(c['close'])>=float(c['open']); col=QColor(GREEN if up else RED)
            p.setPen(QPen(col,1.2)); p.drawLine(int(x),int(y(c['high'])),int(x),int(y(c['low'])))
            top=min(y(c['open']),y(c['close'])); bot=max(y(c['open']),y(c['close']))
            p.fillRect(int(x-body/2),int(top),max(2,int(body)),max(2,int(bot-top)),col)
        p.setPen(QColor(MUTED)); p.drawText(r.left(),self.height()-7, 'Старые свечи слева  •  новые справа')

class MetricCard(QFrame):
    def __init__(self, title, value='—', note=''):
        super().__init__(); self.setObjectName('panel')
        l=QVBoxLayout(self); l.setContentsMargins(16,13,16,13); l.setSpacing(5)
        self.t=QLabel(title); self.t.setObjectName('muted')
        self.v=QLabel(value); self.v.setObjectName('metric')
        self.n=QLabel(note); self.n.setObjectName('muted'); self.n.setWordWrap(True)
        l.addWidget(self.t); l.addWidget(self.v); l.addWidget(self.n)
    def set(self,value,note=None):
        self.v.setText(str(value))
        if note is not None: self.n.setText(note)

class HydraWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('HYDRA AI  •  Терминал EUR/USD'); self.resize(1440,900); self.setMinimumSize(1100,720)
        self.observer=QProcess(self); self.observer.setWorkingDirectory(str(BASE)); self.observer.readyReadStandardOutput.connect(self.read_observer); self.observer.readyReadStandardError.connect(self.read_observer_err); self.observer.finished.connect(self.observer_finished)
        self.ai=QProcess(self); self.ai.setWorkingDirectory(str(BASE)); self.ai.readyReadStandardOutput.connect(self.read_ai); self.ai.readyReadStandardError.connect(self.read_ai_err); self.ai.finished.connect(self.ai_finished)
        self.mode='LIGHT'; self.last_quality=None
        self.last_adaptive_result = None
        self.displayed_closed_candles = []
        self.displayed_archive = False
        self.live_price = None
        self.live_candle = None
        self.connection_status = "STOPPED"
        self.feed_session = None
        self.observer_stdout_buffer = ''
        self.execution_worker = QProcess(self)
        self.execution_worker.setWorkingDirectory(str(BASE))
        self.execution_worker.readyReadStandardOutput.connect(self.read_execution_output)
        self.execution_worker.readyReadStandardError.connect(self.read_execution_error)
        self.execution_worker.finished.connect(self.execution_finished)
        self.demo_autotrade_enabled = False
        self.execution_stdout_buffer = ''
        self.last_live_signal_minute = None
        self.execution_ready = False
        self.execution_pending = False
        self.demo_settings_path = BASE / "observer_data" / "demo_gui_settings.json"
        self.demo_stake = self.load_demo_stake()
        self.build_ui(); self.apply_style()
        self.execution_worker.started.connect(lambda: self.stake_spin.setEnabled(False))
        self.execution_worker.finished.connect(lambda *_: self.stake_spin.setEnabled(True))
        self.timer=QTimer(self); self.timer.timeout.connect(self.refresh_data); self.timer.start(4000); self.refresh_data(); self.check_ollama()
    def load_demo_stake(self):
        try:
            settings = json.loads(self.demo_settings_path.read_text(encoding="utf-8"))
            value = settings.get("stake", 1)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10000:
                return 1
            return value
        except Exception:
            return 1

    def save_demo_stake(self, value):
        value = int(value)
        if not 1 <= value <= 10000:
            return
        self.demo_settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.demo_settings_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"stake": value}, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        tmp.replace(self.demo_settings_path)
        self.demo_stake = value

    def build_ui(self):
        root=QWidget(); self.setCentralWidget(root); outer=QVBoxLayout(root); outer.setContentsMargins(22,18,22,18); outer.setSpacing(14)
        header=QHBoxLayout(); brand=QVBoxLayout(); name=QLabel('HYDRA'); name.setObjectName('brand'); sub=QLabel('ИНТЕЛЛЕКТУАЛЬНЫЙ АНАЛИЗ РЫНКА  /  EUR·USD'); sub.setObjectName('muted'); brand.addWidget(name); brand.addWidget(sub); header.addLayout(brand); header.addStretch()
        self.market_badge=QLabel('● РЫНОК: ОЖИДАНИЕ'); self.market_badge.setObjectName('badge'); header.addWidget(self.market_badge)
        self.light_btn=QPushButton('LIGHT'); self.pro_btn=QPushButton('PRO'); self.light_btn.clicked.connect(lambda:self.set_mode('LIGHT')); self.pro_btn.clicked.connect(lambda:self.set_mode('PRO')); header.addWidget(self.light_btn); header.addWidget(self.pro_btn)
        outer.addLayout(header)
        bar=QHBoxLayout(); self.price=MetricCard('EUR/USD • ПОСЛЕДНЯЯ ЦЕНА'); self.feed=MetricCard('ПОТОК ДАННЫХ','ОСТАНОВЛЕН','Подключение DEMO'); self.quality=MetricCard('КАЧЕСТВО ДАННЫХ','НЕТ ДАННЫХ','Проверка CSV'); self.candles_count=MetricCard('СВЕЧИ','0','В файле наблюдателя')
        self.demo_balance_card = MetricCard(
            'БАЛАНС DEMO', '---', 'Нет подключения'
        )
        for w in [self.price,self.feed,self.quality,self.candles_count,self.demo_balance_card]: bar.addWidget(w)
        outer.addLayout(bar)
        self.stack=QStackedWidget(); outer.addWidget(self.stack,1)
        self.light_page=QWidget(); ll=QVBoxLayout(self.light_page); ll.setContentsMargins(0,0,0,0); ll.setSpacing(12)
        self.signal_panel=QFrame(); self.signal_panel.setObjectName('signal'); sl=QVBoxLayout(self.signal_panel); sl.setContentsMargins(22,18,22,18)
        self.signal_title=QLabel('СИГНАЛ V7 · DEMO'); self.signal_title.setObjectName('muted'); self.signal=QLabel('ОЖИДАНИЕ'); self.signal.setObjectName('signalText'); self.signal_note=QLabel('Ожидание закрытых минутных свечей EUR/USD.'); self.signal_note.setObjectName('muted'); self.signal_note.setWordWrap(True); sl.addWidget(self.signal_title); sl.addWidget(self.signal); sl.addWidget(self.signal_note); ll.addWidget(self.signal_panel)
        self.chart=CandleChart(); self.chart.setObjectName('panel'); ll.addWidget(self.chart,1)
        lower=QHBoxLayout(); self.trend=MetricCard('НАБЛЮДАЕМОЕ ДВИЖЕНИЕ','—','По последним проверенным свечам'); self.last_candle=MetricCard('ПОСЛЕДНЯЯ СВЕЧА UTC','—','Время последней записи'); self.ai_status=MetricCard('ЛОКАЛЬНЫЙ ИИ','НЕ ПРОВЕРЕН','Ollama / Qwen 2.5 7B'); self.adaptive_status=MetricCard('АДАПТИВНЫЙ ОТБОР','WAIT','V7 • 824 кандидата'); lower.addWidget(self.trend); lower.addWidget(self.last_candle); lower.addWidget(self.ai_status); ll.addLayout(lower)
        self.stack.addWidget(self.light_page)
        self.pro_page=QWidget(); pl=QVBoxLayout(self.pro_page); pl.setContentsMargins(0,0,0,0)
        self.tabs=QTabWidget(); pl.addWidget(self.tabs)
        overview=QWidget(); ol=QVBoxLayout(overview); grid=QGridLayout(); self.m5=MetricCard('ИЗМЕНЕНИЕ • 5 МИН','—'); self.m15=MetricCard('ИЗМЕНЕНИЕ • 15 МИН','—'); self.m30=MetricCard('ИЗМЕНЕНИЕ • 30 МИН','—'); self.vol=MetricCard('СРЕДНИЙ ДИАПАЗОН','—'); self.gaps=MetricCard('РАЗРЫВЫ В ИСТОРИИ','—'); self.age=MetricCard('ВОЗРАСТ ПОСЛЕДНЕЙ СВЕЧИ','—');
        for i,w in enumerate([self.m5,self.m15,self.m30,self.vol,self.gaps,self.age]): grid.addWidget(w,i//3,i%3)
        ol.addLayout(grid); ol.addWidget(self.adaptive_status); self.pro_chart=CandleChart(); ol.addWidget(self.pro_chart,1); self.tabs.addTab(overview,'Обзор')
        ai_tab=QWidget(); al=QVBoxLayout(ai_tab); self.ai_output=QTextEdit(); self.ai_output.setReadOnly(True); self.ai_output.setPlaceholderText('Здесь появится результат проверки и локального ИИ-анализа.'); al.addWidget(self.ai_output); self.tabs.addTab(ai_tab,'ИИ-анализ')
        log_tab=QWidget(); logl=QVBoxLayout(log_tab); self.log_output=QTextEdit(); self.log_output.setReadOnly(True); logl.addWidget(self.log_output); self.tabs.addTab(log_tab,'Журнал')
        self.build_demo_trade_panel()
        self.stack.addWidget(self.pro_page)
        controls=QHBoxLayout(); self.start_btn=QPushButton('▶  ЗАПУСТИТЬ СБОР ДАННЫХ'); self.start_btn.clicked.connect(self.toggle_observer); self.analyze_btn=QPushButton('✦  ЗАПУСТИТЬ ИИ-АНАЛИЗ'); self.analyze_btn.clicked.connect(self.run_ai); self.analyze_btn.setObjectName('primary'); self.open_data_btn=QPushButton('ОТКРЫТЬ ПАПКУ ДАННЫХ'); self.open_data_btn.clicked.connect(lambda:subprocess.Popen(['explorer',str(DATA.parent)])); self.demo_btn = QPushButton('DEMO АВТО: ВЫКЛ'); self.demo_btn.clicked.connect(self.toggle_demo_autotrade)
        self.stake_label = QLabel("Ставка DEMO:")
        self.stake_spin = QSpinBox()
        self.stake_spin.setRange(1, 10000)
        self.stake_spin.setValue(self.demo_stake)
        self.stake_spin.setSuffix(" ед.")
        self.stake_spin.setFixedWidth(115)
        self.stake_spin.setToolTip("DEMO stake amount")
        self.stake_spin.valueChanged.connect(self.save_demo_stake)
        self.risk_btn = QPushButton("НАСТРОЙКИ РИСКА")
        self.risk_btn.clicked.connect(self.open_risk_settings)
        controls.addWidget(self.risk_btn)
        self.resume_risk_btn = QPushButton("СБРОС БЛОКИРОВКИ")
        self.resume_risk_btn.clicked.connect(self.resume_risk_stop)
        controls.addWidget(self.resume_risk_btn)
        controls.addWidget(self.start_btn); controls.addWidget(self.analyze_btn); controls.addWidget(self.demo_btn); controls.addWidget(self.stake_label); controls.addWidget(self.stake_spin); controls.addStretch(); controls.addWidget(self.open_data_btn); outer.addLayout(controls)
        footer=QHBoxLayout(); self.footer=QLabel('АНАЛИЗ + DEMO ПО ЯВНОМУ РАЗРЕШЕНИЮ  •  REAL И OTC ЗАПРЕЩЕНЫ'); self.footer.setObjectName('muted'); self.connection=QLabel('Подключение: не запущено'); self.connection.setObjectName('muted'); footer.addWidget(self.footer); footer.addStretch(); footer.addWidget(self.connection); outer.addLayout(footer)
    def build_demo_trade_panel(self):
        from PySide6.QtCore import QTimer

        page = QWidget()
        layout = QVBoxLayout(page)
        grid = QGridLayout()

        fields = [
            ("status", "СТАТУС СДЕЛКИ"),
            ("candidate", "СТРАТЕГИЯ"),
            ("direction", "НАПРАВЛЕНИЕ"),
            ("amount", "СУММА СДЕЛКИ"),
            ("open_price", "ЦЕНА ВХОДА"),
            ("current_price", "ТЕКУЩАЯ ЦЕНА"),
            ("remaining", "ДО ЗАКРЫТИЯ"),
            ("payout", "ВЫПЛАТА"),
            ("potential", "ВОЗМОЖНАЯ ПРИБЫЛЬ"),
            ("result", "РЕЗУЛЬТАТ СДЕЛКИ"),
            ("daily_net", "ДНЕВНОЙ ИТОГ"),
            ("streak", "ПРОИГРЫШЕЙ ПОДРЯД"),
        ]

        self.trade_cards = {}
        self.trade_expiry_timestamp = None
        self.trade_active = False

        for index, (key, title) in enumerate(fields):
            card = MetricCard(title, "---")
            self.trade_cards[key] = card
            grid.addWidget(card, index // 3, index % 3)

        layout.addLayout(grid)
        layout.addStretch()

        self.tabs.addTab(page, "СДЕЛКА DEMO")

        self.trade_timer = QTimer(self)
        self.trade_timer.timeout.connect(
            self.refresh_demo_trade_panel
        )
        self.trade_timer.start(1000)

    def refresh_demo_trade_panel(self):
        import time

        if not self.trade_active:
            return

        if (
            self.connection_status == "CONNECTED"
            and self.live_price is not None
        ):
            self.trade_cards["current_price"].set(
                f"{self.live_price:.5f}",
                "Observer quote"
            )
        else:
            self.trade_cards["current_price"].set("---")

        if self.trade_expiry_timestamp is None:
            return

        remaining = max(
            0,
            int(self.trade_expiry_timestamp - time.time())
        )

        minutes, seconds = divmod(remaining, 60)

        self.trade_cards["remaining"].set(
            f"{minutes:02d}:{seconds:02d}",
            "Estimated expiry"
        )

        if remaining == 0:
            self.trade_cards["status"].set(
                "WAIT RESULT",
                "Awaiting broker confirmation"
            )

    def update_demo_trade_panel(self, payload):
        status = payload.get("status")
        cards = self.trade_cards

        if status == "SUBMITTING":
            self.trade_active = False
            self.trade_expiry_timestamp = None

            for key in (
                "open_price", "current_price", "remaining",
                "payout", "potential", "result"
            ):
                cards[key].set("---")

            cards["status"].set("SUBMITTING")
            cards["candidate"].set(
                str(payload.get("candidate_id", "---"))
            )
            cards["direction"].set(
                str(payload.get("direction", "---"))
            )
            cards["amount"].set(
                str(payload.get("stake", "---"))
            )

        elif status == "OPENED":
            if payload.get("mode") != "DEMO":
                return

            self.trade_active = True
            self.trade_expiry_timestamp = float(
                payload["estimated_expiry_timestamp"]
            )

            cards["status"].set(
                "OPENED", "Confirmed by broker"
            )
            cards["candidate"].set(
                str(payload.get("candidate_id", "---"))
            )
            cards["direction"].set(
                str(payload.get("direction", "---"))
            )
            cards["amount"].set(
                str(payload.get("amount", "---"))
            )
            cards["open_price"].set(
                str(payload.get("open_price", "---"))
            )
            cards["payout"].set(
                str(payload.get("payout_percent", "---")) + "%"
            )
            cards["potential"].set(
                str(payload.get("potential_profit", "---")),
                "Estimated"
            )

            self.refresh_demo_trade_panel()

        elif status == "CLOSED":
            self.trade_active = False
            self.trade_expiry_timestamp = None

            cards["status"].set(
                "CLOSED", "Confirmed by broker"
            )
            cards["remaining"].set("00:00")
            cards["current_price"].set(
                str(payload.get("close_price", "---")),
                "Broker close price"
            )
            cards["result"].set(
                str(payload.get("profit", "---")),
                "Reported broker profit"
            )

        elif status == "RISK_STATUS":
            cards["daily_net"].set(
                str(payload.get("daily_net", "---"))
            )
            cards["streak"].set(
                str(payload.get("loss_streak", "---"))
            )

        elif status == "RISK_STOP":
            cards["status"].set(
                "RISK STOP",
                str(payload.get("reason", "---"))
            )

        elif status == "HALTED":
            self.trade_active = False
            self.trade_expiry_timestamp = None
            cards["status"].set(
                "HALTED", "Manual review required"
            )
            cards["remaining"].set("---")

    def apply_style(self):
        self.setStyleSheet(f'''QMainWindow,QWidget{{background:{DARK};color:{TEXT};font-family:"Segoe UI";font-size:13px}} QFrame#panel,QFrame#signal{{background:{PANEL};border:1px solid {BORDER};border-radius:14px}} QLabel#brand{{font-size:30px;font-weight:800;letter-spacing:5px;color:{CYAN}}} QLabel#muted{{color:{MUTED};font-size:11px}} QLabel#metric{{font-size:24px;font-weight:700;color:{TEXT}}} QLabel#badge{{background:{PANEL2};border:1px solid {BORDER};border-radius:10px;padding:9px 13px;color:{AMBER};font-weight:700}} QLabel#signalText{{font-size:36px;font-weight:800;color:{AMBER};padding:4px 0}} QPushButton{{background:{PANEL2};color:{TEXT};border:1px solid {BORDER};border-radius:9px;padding:10px 15px;font-weight:700}} QPushButton:hover{{border-color:{CYAN};color:{CYAN}}} QPushButton#primary{{background:#16445a;border-color:#28718b;color:#eaffff}} QPushButton:disabled{{color:#5f6d7c;background:#111923}} QTabWidget::pane{{border:1px solid {BORDER};border-radius:10px;background:{PANEL}}} QTabBar::tab{{background:{PANEL2};padding:10px 18px;border-top-left-radius:8px;border-top-right-radius:8px;color:{MUTED}}} QTabBar::tab:selected{{background:{PANEL};color:{CYAN}}} QTextEdit{{background:#0e1621;border:1px solid {BORDER};border-radius:10px;padding:12px;color:{TEXT}}}''')
    def set_mode(self,mode): self.mode=mode; self.stack.setCurrentIndex(0 if mode=='LIGHT' else 1); self.light_btn.setStyleSheet('color:'+CYAN if mode=='LIGHT' else ''); self.pro_btn.setStyleSheet('color:'+CYAN if mode=='PRO' else '')
    def log(self,text):
        stamp=datetime.now().strftime('%H:%M:%S'); line=f'[{stamp}] {text}'
        self.log_output.append(line)

    def refresh_offline_history(self):
        archive = BASE / "observer_data" / "research" / "eurusd_normalized_minus2h.csv"
        if not archive.is_file():
            self.adaptive_status.set('WAIT', 'Подключите демопоток для V7')
            return
        key = archive.stat().st_mtime_ns

        if getattr(self, "_offline_history_key", None) == key:
            return

        q = load_offline_archive(archive)
        self.last_quality = None
        candles = q["candles"]

        self.market_badge.setText("OFFLINE - HISTORICAL")
        self.market_badge.setStyleSheet(f"color:{AMBER}")
        self.feed.set("OFFLINE", "Research only")
        self.quality.set(q["status"], "Historical archive")
        self.candles_count.set(len(candles))
        self.adaptive_status.set("WAIT", "Live trading blocked")
        self.signal.setText("WAIT")
        self.signal_note.setText("Historical analysis only")

        if q["status"] == "INVALID" or len(candles) < 200:
            self.log("Historical archive validation failed")
            return

        recent = candles[-200:]
        last = recent[-1]

        self.displayed_closed_candles = recent
        self.displayed_archive = True
        self.chart.set_candles(recent)
        self.pro_chart.set_candles(recent)
        self.price.set(f"{last['close']:.5f}", "Historical close")
        self.last_candle.set(last["time"].strftime("%d.%m.%Y %H:%M UTC"))
        self.gaps.set(len(q["report"]["gaps"]))

        continuous = all(
            (b["time"] - a["time"]).total_seconds() == 60
            for a, b in zip(recent[:-1], recent[1:])
        )

        if continuous:
            result = analyze_candles(recent, payout=0.92)
            self.signal_note.setText(
                "HISTORICAL: " + str(result.get("signal", "WAIT"))
                + " | " + str(result.get("reason", ""))
            )
            self.m5.set(self.change(recent, 5))
            self.m15.set(self.change(recent, 15))
            self.m30.set(self.change(recent, 30))
            avg = sum(float(c["high"] - c["low"]) / 0.0001 for c in recent) / len(recent)
            self.vol.set(f"{avg:.2f} пипса")
            pct = (float(last["close"]) / float(recent[0]["close"]) - 1) * 100
            self.trend.set(f"{pct:+.4f}%", "Историческое окно 200 свечей")
            self.refresh_offline_adaptive(candles)

        self._offline_history_key = key
        self.log("Offline history loaded: " + str(len(candles)))

    def refresh_offline_adaptive(self, candles):
        from hydra_demo.adaptive import classify_regime
        from hydra_demo.engine import candidate_signals
        from collections import Counter
        self.last_adaptive_result = None
        try:
            bars = [DemoCandle(c['time'].astimezone(timezone.utc), float(c['open']), float(c['high']), float(c['low']), float(c['close'])) for c in candles]
            regime = classify_regime(bars)
            signals = candidate_signals(bars)
            counts = Counter(s.candidate_id for s in signals)
            ids = ('CAND-001', 'CAND-008', 'CAND-010', 'CAND-012', 'CAND-014')
            summary = ' | '.join(f'{cid}: {counts[cid]}' for cid in ids)
            self.adaptive_status.set(f'{regime.name} / WAIT', f'Исторический режим; {regime.details}. Торговля заблокирована.\n{summary}')
            self.log('Исторические сигналы (не сделки): ' + summary)
            if signals:
                latest = max(signals, key=lambda x: datetime.fromisoformat(x.entry_time.replace('Z', '+00:00')))
                self.log(f'Последний исторический сигнал: {latest.candidate_id} {latest.direction} {latest.expiry_minutes} мин; {latest.entry_time}; {latest.reason}')
        except Exception as exc:
            self.adaptive_status.set('WAIT', f'Ошибка исторического анализа: {exc}')
            self.log(f'Ошибка исторического анализа: {exc}')

    def refresh_data(self):
        try:
            if self.connection_status == "STOPPED":
                self.refresh_offline_history()
                return
            q = load_and_check(DATA, revision_window=LIVE_CONTEXT_MINUTES)
            self.last_quality = q
            report = q["report"]
            self.candles_count.set(report["rows_total"], "Строк в CSV демопотока")
            error = next(iter(report["errors"]), "")
            count = report.get("revision_conflict_minutes", 0)
            if count:
                error = f"Расхождения OHLC • {count} мин"
            self.quality.set(q["status"], error or f"Разрывов: {len(report['gaps'])}")
            ready = (
                self.connection_status == "CONNECTED"
                and completed_window_ready(q, datetime.now(timezone.utc))
            )
            if ready:
                candles = q["candles"]
                recent = candles[-200:]
                self.displayed_closed_candles = recent
                self.displayed_archive = False
                self.chart.set_candles(recent, self.live_candle)
                self.pro_chart.set_candles(recent, self.live_candle)
                last = recent[-1]
                if self.live_price is not None:
                    self.price.set(f"{self.live_price:.5f}", "Текущая цена • Pocket Option DEMO")
                else:
                    self.price.set(f"{last['close']:.5f}", "Последняя цена закрытия")
                self.last_candle.set(last["time"].strftime("%d.%m.%Y %H:%M UTC"), "Демопоток")
                if self.last_adaptive_result is None:
                    self.adaptive_status.set("READY", f"V7 · {len(candidates())} кандидата")
                    self.signal_note.setText("Демопоток готов. Ожидание сигнала V7.")
                start = recent[0]["close"]
                pct = (last["close"] / start - 1) * 100
                direction = "Рост" if pct > 0 else "Снижение" if pct < 0 else "Без изменения"
                self.trend.set(f"{direction}  {pct:+.4f}%", "Изменение внутри рабочего окна 200 свечей")
                self.m5.set(self.change(candles, 5))
                self.m15.set(self.change(candles, 15))
                self.m30.set(self.change(candles, 30))
                avg = sum(float(bar["high"] - bar["low"]) / 0.0001 for bar in recent) / len(recent)
                self.vol.set(f"{avg:.2f} пипса")
                age = report["latest_age_seconds"]
                self.age.set(f"{age / 60:.1f} мин")
                self.market_badge.setText("● ДАННЫЕ СВЕЖИЕ")
                self.market_badge.setStyleSheet(f"color:{GREEN}")
            else:
                self.last_adaptive_result = None
                note = error or "Ожидание 275 закрытых свечей M1"
                snapshot = self.displayed_closed_candles
                if snapshot:
                    source = "Исторический архив" if self.displayed_archive else "Последние проверенные свечи"
                    self.chart.set_candles(snapshot)
                    self.pro_chart.set_candles(snapshot)
                    last = snapshot[-1]
                    self.price.set(f"{last['close']:.5f}", source)
                    self.last_candle.set(last["time"].strftime("%d.%m.%Y %H:%M UTC"), source)
                    note += f" · На графике: {source.lower()}"
                else:
                    self.price.set("—", "Ожидание проверенных свечей")
                self.adaptive_status.set("WAIT", note)
                self.signal.setText("WAIT")
                self.signal_note.setText(note)
                self.trend.set("—", "Демопоток восстанавливается")
                self.age.set("—")
                for card in (self.m5, self.m15, self.m30, self.vol):
                    card.set("—")
                self.market_badge.setText("● ВОССТАНОВЛЕНИЕ")
                self.market_badge.setStyleSheet(f"color:{AMBER}")
            self.gaps.set(len(report["gaps"]), "Разрывы в CSV демопотока")
            if self.observer.state() == QProcess.ProcessState.Running:
                self.start_btn.setText('Отключить поток')

                if self.connection_status == "CONNECTED":
                    self.feed.set("ПОДКЛЮЧЕНО", "Pocket Option DEMO")
                elif self.connection_status == "DISCONNECTED":
                    self.feed.set(
                        "ПЕРЕПОДКЛЮЧЕНИЕ",
                        "Connection lost; reconnecting"
                    )
                else:
                    self.feed.set(
                        "ПОДКЛЮЧЕНИЕ",
                        "Waiting for DEMO connection"
                    )
            else:
                self.feed.set("ОТКЛЮЧЕНО", "Поток не запущен")
                self.start_btn.setText('Подключить поток')
        except Exception as e:
            self.last_quality = None
            self.last_adaptive_result = None
            self.adaptive_status.set('WAIT', 'Не удалось прочитать свечи')
            self.log('Ошибка обновления панели: '+str(e))
    @staticmethod
    def change(candles,minutes):
        if len(candles)<=minutes: return 'Недостаточно данных'
        sample=candles[-(minutes+1):]
        if any((b['time']-a['time']).total_seconds()!=60 for a,b in zip(sample[:-1],sample[1:])): return 'Есть разрыв'
        return f'{(sample[-1]["close"]/sample[0]["close"]-1)*100:+.5f}%'
    def toggle_observer(self):
        if self.observer.state() == QProcess.ProcessState.Running:
            self.log("Stopping data feed...")
            self.observer.terminate()
            if not self.observer.waitForFinished(5000):
                self.log("Force stopping observer.")
                self.observer.kill()
                self.observer.waitForFinished(3000)
            return

        if sys.platform != "win32":
            QMessageBox.warning(self, "Windows", "Windows only.")
            return

        token, accepted = QInputDialog.getText(
            self,
            "Pocket Option DEMO",
            "Enter Guest Token:",
            QLineEdit.EchoMode.Password
        )

        token = token.strip()
        if not accepted or not token:
            return

        if getattr(sys, "frozen", False):
            observer_exe = (
                Path(sys.executable).resolve().parent.parent
                / "HydraObserver"
                / "HydraObserver.exe"
            )
            if not observer_exe.exists():
                QMessageBox.critical(
                    self,
                    "Observer not found",
                    f"Observer file not found:\n{observer_exe}"
                )
                return
            program = str(observer_exe)
            arguments = []
        else:
            python = BASE / ".venv" / "Scripts" / "python.exe"
            if not python.exists():
                QMessageBox.critical(
                    self,
                    "Python not found",
                    f"Interpreter not found:\n{python}"
                )
                return
            program = str(python)
            arguments = ["-u", str(BASE / "guest_feed_reconnect.py")]

        self.live_price = None
        self.live_candle = None
        self.observer_stdout_buffer = ''

        env = QProcessEnvironment.systemEnvironment()
        env.insert("HYDRA_GUEST_TOKEN", token)
        self.feed_marker = DATA.parent / f"feed-{uuid.uuid4().hex}.json"
        env.insert("HYDRA_V7_FEED_MARKER", str(self.feed_marker))
        self.observer.setProcessEnvironment(env)
        self.observer.setWorkingDirectory(str(BASE))
        self.connection_status = "CONNECTING"
        self.connection.setText("Connecting...")
        self.observer.start(program, arguments)

        if not self.observer.waitForStarted(5000):
            self.connection_status = "STOPPED"
            self.feed_session = None
            QMessageBox.critical(
                self,
                "Startup error",
                "Unable to start observer. Check the log."
            )
            return

        self.log("Guest Feed Collector started.")
        self.connection.setText("Starting...")

    def process_live_candidate_signals(self, live_candle, tick_time, price):
        if self.connection_status != "CONNECTED":
            return
        now = datetime.now(timezone.utc)
        entry = now.replace(second=0, microsecond=0)
        if (live_candle["time"] != entry or self.last_live_signal_minute == entry
                or not -2 <= (now - tick_time).total_seconds() <= 5
                or not 0 <= (now - entry).total_seconds() <= 8):
            return
        try:
            if not completed_window_ready(self.last_quality, now):
                # The collector flushes the closed candle before emitting a tick.
                self.last_quality = load_and_check(DATA, now=now, revision_window=LIVE_CONTEXT_MINUTES)
            if not completed_window_ready(self.last_quality, now):
                return
            self.last_live_signal_minute = entry
            selected, reason = evaluate(self.last_quality["candles"], entry)
            self.last_adaptive_result = selected, reason
            if selected is None:
                self.adaptive_status.set("READY", reason)
                self.signal.setText("WAIT")
                self.signal_note.setText(reason)
                return
            self.adaptive_status.set(selected.id, reason)
            self.signal.setText(f"{selected.direction} · {selected.expiry} мин")
            self.signal_note.setText(reason)
            if (not self.demo_autotrade_enabled or not self.execution_ready
                    or self.execution_pending
                    or self.execution_worker.state() != QProcess.ProcessState.Running):
                return
            payload = {
                "candidate_id": selected.id, "direction": selected.direction,
                "signal_time": (entry - timedelta(minutes=1)).isoformat(),
                "entry_time": entry.isoformat(), "expiry_minutes": selected.expiry,
                "tick_time": tick_time.isoformat(), "entry_price": price,
                "feed_session": self.feed_session,
            }
            written = self.execution_worker.write(json.dumps(payload).encode("utf-8") + b"\n")
            self.execution_pending = written > 0
        except Exception as exc:
            self.adaptive_status.set("WAIT", "Ошибка вычисления V7")
            self.log(f"Сигнал V7 заблокирован: {exc}")

    def resume_risk_stop(self):
        from hydra_demo.risk_control import manual_resume

        if (
            self.demo_autotrade_enabled
            or self.execution_worker.state()
            != QProcess.ProcessState.NotRunning
        ):
            QMessageBox.warning(
                self, "DEMO",
                "Stop the execution worker first."
            )
            return

        path = BASE / "observer_data" / "demo_execution_state.json"

        if not path.exists():
            QMessageBox.information(
                self, "DEMO", "No saved risk stop."
            )
            return

        try:
            state = json.loads(path.read_text(encoding="utf-8"))

            if not isinstance(state, dict):
                raise RuntimeError("Invalid execution state")

            if not isinstance(state.get("signals"), dict):
                raise RuntimeError("Invalid signal state")

            if state.get("halted") or any(
                not isinstance(item, dict)
                or item.get("status") != "CLOSED"
                for item in state["signals"].values()
            ):
                raise RuntimeError(
                    "Unresolved order requires manual review"
                )

            if not state.get("risk_stop_reason"):
                QMessageBox.information(
                    self, "DEMO", "No active risk stop."
                )
                return

            answer = QMessageBox.question(
                self,
                "DEMO RISK RESET",
                "Reset consecutive losses and risk stop? "
                "Daily financial result will be preserved. "
                "Trading will remain disabled.",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )

            if answer != QMessageBox.StandardButton.Yes:
                return

            manual_resume(state)

            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(state, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
            tmp.replace(path)

            self.log("DEMO risk stop manually reset")

            QMessageBox.information(
                self, "DEMO",
                "Risk stop reset. Trading remains disabled."
            )

        except Exception as exc:
            QMessageBox.critical(
                self, "Risk reset blocked", str(exc)
            )

    def load_risk_settings(self):
        from hydra_demo.risk_control import RiskConfig

        path = BASE / "observer_data" / "risk_settings.json"

        if not path.exists():
            return RiskConfig()

        return RiskConfig(
            **json.loads(path.read_text(encoding="utf-8"))
        )

    def open_risk_settings(self):
        from PySide6.QtWidgets import (
            QDialog, QFormLayout, QCheckBox,
            QDialogButtonBox,
        )
        from dataclasses import asdict
        from hydra_demo.risk_control import RiskConfig

        if (
            self.demo_autotrade_enabled
            or self.execution_worker.state()
            != QProcess.ProcessState.NotRunning
        ):
            QMessageBox.warning(
                self, "DEMO",
                "Stop DEMO trading before changing risk settings."
            )
            return

        try:
            config = self.load_risk_settings()
        except Exception as exc:
            QMessageBox.critical(self, "Risk settings", str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("DEMO RISK SETTINGS")
        dialog.setMinimumWidth(420)

        layout = QFormLayout(dialog)

        daily_enabled = QCheckBox("Enable daily loss limit")
        daily_enabled.setChecked(config.daily_enabled)

        daily_limit = QSpinBox()
        daily_limit.setRange(1, 10000)
        daily_limit.setValue(config.daily_limit_units)
        daily_limit.setEnabled(config.daily_enabled)
        daily_enabled.toggled.connect(daily_limit.setEnabled)

        streak_enabled = QCheckBox("Enable consecutive loss limit")
        streak_enabled.setChecked(config.streak_enabled)

        streak_limit = QSpinBox()
        streak_limit.setRange(1, 10000)
        streak_limit.setValue(config.streak_limit)
        streak_limit.setEnabled(config.streak_enabled)
        streak_enabled.toggled.connect(streak_limit.setEnabled)

        layout.addRow(daily_enabled)
        layout.addRow("Daily limit (stake units)", daily_limit)
        layout.addRow(streak_enabled)
        layout.addRow("Consecutive losses", streak_limit)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        config = RiskConfig(
            daily_enabled=daily_enabled.isChecked(),
            daily_limit_units=daily_limit.value(),
            streak_enabled=streak_enabled.isChecked(),
            streak_limit=streak_limit.value(),
        )

        path = BASE / "observer_data" / "risk_settings.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(asdict(config), indent=2),
                encoding="utf-8"
            )
            tmp.replace(path)
        except OSError as exc:
            QMessageBox.critical(self, "Risk settings", str(exc))
            return

        self.log("DEMO risk settings saved")

    def toggle_demo_autotrade(self):
        if self.demo_autotrade_enabled:
            self.demo_autotrade_enabled = False
            self.demo_btn.setText("DEMO АВТО: ОСТАНОВКА")
            if self.execution_worker.state() == QProcess.ProcessState.Running:
                self.execution_worker.write(b'{"command":"STOP"}\n')
                self.execution_worker.waitForBytesWritten(1000)
            return
        if self.execution_worker.state() == QProcess.ProcessState.Running:
            QMessageBox.information(self, "DEMO", "Исполнитель ещё завершает предыдущую операцию. Дождись статуса STOPPED.")
            return
        if self.connection_status != "CONNECTED" or not completed_window_ready(self.last_quality, datetime.now(timezone.utc)):
            QMessageBox.warning(self, "DEMO заблокирован", "Сначала запусти сбор данных и дождись свежего непрерывного потока EURUSD.")
            return
        stake = self.stake_spin.value()
        answer = QMessageBox.question(
            self,
            "DEMO confirmation",
            (
                "DEMO TEST MODE. EURUSD only. REAL and OTC prohibited.\n\n"
                f"Stake: {stake}.\n"
                "Limits are configured in risk settings.\n"
                "Low payout is permitted in DEMO test mode.\n"
                "Enable automatic DEMO trading?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        env = QProcessEnvironment.systemEnvironment()
        env.insert("HYDRA_DEMO_AUTOTRADE", "1")
        env.insert("HYDRA_ACCOUNT_MODE", "DEMO")
        env.insert("HYDRA_INSTRUMENT", "EURUSD")
        env.insert("HYDRA_ALLOW_OTC", "0")
        env.insert("HYDRA_DEMO_TEST_MODE", "1")
        env.insert("HYDRA_DEMO_STAKE", str(stake))

        try:
            risk = self.load_risk_settings()
        except Exception as exc:
            QMessageBox.critical(self, "Risk settings", str(exc))
            return

        env.insert(
            "HYDRA_DAILY_LIMIT_ENABLED",
            "1" if risk.daily_enabled else "0"
        )
        env.insert(
            "HYDRA_DAILY_LIMIT_UNITS",
            str(risk.daily_limit_units)
        )
        env.insert(
            "HYDRA_STREAK_LIMIT_ENABLED",
            "1" if risk.streak_enabled else "0"
        )
        env.insert(
            "HYDRA_STREAK_LIMIT",
            str(risk.streak_limit)
        )
        env.insert("HYDRA_V7_FEED_MARKER", str(self.feed_marker))
        self.execution_worker.setProcessEnvironment(env)
        self.execution_ready = False
        self.execution_pending = False
        if getattr(sys, "frozen", False):
            worker_exe = BASE / "HydraDemoExecution" / "HydraDemoExecution.exe"
            if not worker_exe.exists():
                QMessageBox.critical(self, "Исполнитель не найден", f"Не найден файл:\n{worker_exe}\nСначала собери HydraDemoExecution.spec.")
                return
            program, arguments = str(worker_exe), []
        else:
            python = BASE / ".venv" / "Scripts" / "python.exe"
            if not python.exists():
                python = Path(sys.executable)
            program, arguments = str(python), ["-u", str(BASE / "demo_execution_worker.py")]
        self.execution_worker.setWorkingDirectory(str(BASE))
        self.execution_worker.start(program, arguments)
        if not self.execution_worker.waitForStarted(5000):
            QMessageBox.critical(self, "DEMO", "Не удалось запустить DEMO-исполнитель. Сделки не отправляются.")
            return
        self.demo_autotrade_enabled = True
        self.demo_btn.setText("DEMO АВТО: ВКЛ")
        self.log(f"V7 DEMO запущен. Ставка {stake}, лимиты из настроек риска.")

    def read_execution_output(self):
        chunk = bytes(self.execution_worker.readAllStandardOutput()).decode("utf-8", "replace")
        self.execution_stdout_buffer += chunk
        while "\n" in self.execution_stdout_buffer:
            line, self.execution_stdout_buffer = self.execution_stdout_buffer.split("\n", 1)
            line = line.rstrip("\r")
            if not line:
                continue
            if line.startswith("HYDRA_EXECUTION|"):
                try:
                    payload = json.loads(line.split("|", 1)[1])
                    if payload.get("status") == "BALANCE":
                        from decimal import Decimal
                        try:
                            balance = Decimal(str(payload.get("balance")))
                            if (
                                payload.get("mode") == "DEMO"
                                and balance.is_finite()
                                and balance >= 0
                            ):
                                formatted = f"{balance:,.2f}".replace(",", " ")
                                self.demo_balance_card.set(
                                    formatted, "Confirmed by broker"
                                )
                            else:
                                self.demo_balance_card.set(
                                    "---", "Balance not confirmed"
                                )
                        except (ArithmeticError, ValueError):
                            self.demo_balance_card.set(
                                "---", "Invalid balance"
                            )

                    elif payload.get("status") == "RECONNECTING":
                        self.demo_balance_card.set(
                            "---", payload.get("reason") or "Подключение DEMO-исполнителя"
                        )

                    elif payload.get("status") == "BALANCE_UNAVAILABLE":
                        self.demo_balance_card.set(
                            "---", payload.get("reason") or "Баланс DEMO пока не подтверждён"
                        )

                    self.update_demo_trade_panel(payload)
                    status = payload.get("status")
                    if status == "READY":
                        self.execution_ready = True
                    elif status in {"RECONNECTING", "HALTED", "RISK_STOP", "ERROR", "STOPPED"}:
                        self.execution_ready = False
                    if status in {"REJECTED", "CLOSED", "DUPLICATE_BLOCKED", "SIGNAL_DONE"}:
                        self.execution_pending = False
                    self.log("DEMO исполнитель: " + str(payload))
                    if payload.get("status") == "STOPPED":
                        self.demo_autotrade_enabled = False
                        self.demo_btn.setText("DEMO АВТО: ВЫКЛ")
                except (ValueError, TypeError):
                    self.log("DEMO исполнитель: " + line)
            else:
                self.log("DEMO исполнитель: " + line)

    def read_execution_error(self):
        text = bytes(self.execution_worker.readAllStandardError()).decode("utf-8", "replace").strip()
        if text:
            self.log("DEMO исполнитель stderr: " + text[-1000:])

    def execution_finished(self, code, status):
        self.demo_balance_card.set("---", "Disconnected")
        if self.trade_active:
            self.trade_active = False
            self.trade_expiry_timestamp = None
            self.trade_cards["status"].set(
                "UNCONFIRMED", "Worker disconnected"
            )
            self.trade_cards["remaining"].set("---")
        self.demo_autotrade_enabled = False
        self.execution_ready = False
        self.execution_pending = False
        self.demo_btn.setText("DEMO АВТО: ВЫКЛ")
        self.log(f"DEMO исполнитель завершён; code={code}, status={status}.")

    def handle_live_tick(self, payload):
        try:
            tick_time = datetime.fromisoformat(payload["time"])
            minute = datetime.fromisoformat(payload["minute"])

            price = float(payload["price"])
            candle = {
                "time": minute,
                "open": float(payload["open"]),
                "high": float(payload["high"]),
                "low": float(payload["low"]),
                "close": float(payload["close"]),
            }

            values = [
                price, candle["open"], candle["high"],
                candle["low"], candle["close"]
            ]

            if not all(0 < v < float("inf") for v in values):
                raise ValueError("Invalid live price")

            if (
                candle["low"] > min(candle["open"], candle["close"])
                or candle["high"] < max(candle["open"], candle["close"])
                or candle["low"] > candle["high"]
            ):
                raise ValueError("Invalid live OHLC")

            if tick_time.tzinfo is None or minute.tzinfo is None:
                raise ValueError("LIVE timestamps must include timezone")

            if self.connection_status != "CONNECTED":
                return
            if minute.astimezone(timezone.utc) != tick_time.astimezone(timezone.utc).replace(second=0, microsecond=0):
                raise ValueError("Tick minute mismatch")
            now = datetime.now(timezone.utc)
            if (minute != now.replace(second=0, microsecond=0)
                    or not -2 <= (now - tick_time).total_seconds() <= 5):
                return
            self.live_price = price
            self.live_candle = candle

            self.price.set(
                f"{price:.5f}",
                "Current price - Pocket Option DEMO"
            )

            self.process_live_candidate_signals(candle, tick_time, price)
            if completed_window_ready(self.last_quality, now):
                recent = self.last_quality["candles"][-200:]
                self.displayed_closed_candles = recent
                self.displayed_archive = False
                self.chart.set_candles(recent, candle)
                self.pro_chart.set_candles(recent, candle)

        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            self.log("LIVE processing error: " + str(exc))

    def read_observer(self):
        chunk = bytes(
            self.observer.readAllStandardOutput()
        ).decode("utf-8", "replace")

        self.observer_stdout_buffer += chunk

        while "\n" in self.observer_stdout_buffer:
            line, self.observer_stdout_buffer = (
                self.observer_stdout_buffer.split("\n", 1)
            )
            line = line.rstrip("\r")

            if not line:
                continue

            if line.startswith("HYDRA_STATUS|"):
                try:
                    payload = json.loads(line[len("HYDRA_STATUS|"):])
                    if not isinstance(payload, dict):
                        raise ValueError("Status payload is not an object")
                    status = payload.get("status")
                    if status not in {"CONNECTING", "CONNECTED", "DISCONNECTED"}:
                        raise ValueError("Unknown connection status")

                    self.connection_status = status
                    self.feed_session = payload.get("time") if status == "CONNECTED" else None
                    if status != "CONNECTED":
                        self.last_quality = None
                        self.last_adaptive_result = None
                        self.live_price = None
                        self.live_candle = None
                        self.adaptive_status.set("WAIT", "Восстановление 275 закрытых свечей")
                        self.signal.setText("WAIT")

                    if status == "CONNECTING":
                        self.connection.setText("Connecting...")
                        self.log("DEMO: connecting.")
                    elif status == "CONNECTED":
                        self.connection.setText("DEMO connected")
                        self.log("DEMO: connection confirmed.")
                    elif status == "DISCONNECTED":
                        self.live_price = None
                        self.live_candle = None
                        self.connection.setText(
                            "Connection lost, reconnecting..."
                        )
                        self.log(
                            "DEMO: connection lost. "
                            + str(payload.get("details", ""))
                        )

                    self.refresh_data()
                except (json.JSONDecodeError, TypeError, ValueError) as exc:
                    self.log("HYDRA_STATUS error: " + str(exc))
                continue

            if line.startswith("HYDRA_TICK|"):
                try:
                    payload = json.loads(line[len("HYDRA_TICK|"):])
                    self.handle_live_tick(payload)
                except json.JSONDecodeError as exc:
                    self.log("LIVE JSON error: " + str(exc))
                continue

            self.log(line)


    def read_observer_err(self):
        text = bytes(self.observer.readAllStandardError()).decode('utf-8', 'replace').strip()
        if text:
            self.log("Observer: " + text)

    def observer_finished(self, *args):
        if self.execution_worker.state() == QProcess.ProcessState.Running:
            self.demo_autotrade_enabled = False
            self.execution_worker.write(b'{"command":"STOP"}\n')
            self.execution_worker.waitForBytesWritten(1000)
        self.live_price = None
        self.live_candle = None
        self.connection_status = "STOPPED"
        self.feed_session = None
        self.last_quality = None
        self.last_adaptive_result = None
        self._offline_history_key = None
        self.observer_stdout_buffer = ''
        marker = getattr(self, "feed_marker", None)
        if marker is not None:
            marker.unlink(missing_ok=True)
        code = args[0] if args else "unknown"
        self.log(f"Observer stopped. Code: {code}")
        self.connection.setText('Подключение: отключено')
        self.start_btn.setText('Подключить поток')
        self.refresh_data()

    def run_ai(self):
        if self.connection_status != "CONNECTED":
            QMessageBox.warning(self, "Анализ недоступен", "Подключите демопоток.")
            return
        if self.ai.state()==QProcess.ProcessState.Running: return
        q=self.last_quality
        if not q or q['status']!='FRESH' or len(q['candles'])<200:
            QMessageBox.warning(self,'Анализ недоступен','Для ИИ-анализа нужны свежие данные и минимум 200 корректных непрерывных свечей.'); return
        recent=q['candles'][-200:]
        if any((b['time']-a['time']).total_seconds()!=60 for a,b in zip(recent[:-1],recent[1:])):
            QMessageBox.warning(self,'Анализ заблокирован','В последних 200 свечах есть временной разрыв.'); return
        if getattr(sys, "frozen", False):
            analyzer_exe = BASE / "HydraAnalyzer" / "HydraAnalyzer.exe"
            if not analyzer_exe.exists():
                QMessageBox.critical(
                    self,
                    "Analyzer not found",
                    f"File not found:\n{analyzer_exe}"
                )
                return
            program = str(analyzer_exe)
            arguments = []
        else:
            python = BASE / ".venv" / "Scripts" / "python.exe"
            if not python.exists():
                python = Path(sys.executable)
            program = str(python)
            arguments = ["-u", str(BASE / "hydra_ai_analyzer.py")]

        self.ai_output.append('\nStarting local Qwen 2.5 7B analysis...')
        env = QProcessEnvironment.systemEnvironment()
        env.insert("HYDRA_V7_ANALYSIS_ARCHIVE", str(DATA))
        self.ai.setProcessEnvironment(env)
        self.ai.start(program, arguments)
        self.analyze_btn.setEnabled(False)
        self.ai_status.set("RUNNING", "Waiting for Ollama response")
    def read_ai(self):
        text=bytes(self.ai.readAllStandardOutput()).decode('utf-8','replace')
        if text: self.ai_output.append(text); self.log('ИИ-анализ: получен вывод.')
    def read_ai_err(self):
        text=bytes(self.ai.readAllStandardError()).decode('utf-8','replace')
        if text: self.ai_output.append(text); self.log('ИИ stderr: '+text[-500:])
    def ai_finished(self,code,status):
        self.analyze_btn.setEnabled(True)
        if code==0: self.ai_status.set('ЗАВЕРШЁН','Смотри вкладку «ИИ-анализ»'); self.log('ИИ-анализ завершён успешно.')
        else: self.ai_status.set('ОШИБКА','Проверь Ollama и журнал'); self.log(f'ИИ-анализ завершился с кодом {code}.')
        if AI_LOG.exists():
            try: self.ai_output.setPlainText(AI_LOG.read_text(encoding='utf-8',errors='replace')[-20000:])
            except Exception: pass
    def check_ollama(self):
        try:
            with urllib.request.urlopen('http://localhost:11434/api/tags',timeout=2) as r: data=json.loads(r.read())
            models=[m.get('name','') for m in data.get('models',[])]
            ok=any(x.startswith('qwen2.5:7b') for x in models)
            self.ai_status.set('ГОТОВ' if ok else 'OLLAMA ЕСТЬ','Qwen 2.5 7B найден' if ok else 'Модель qwen2.5:7b не найдена')
        except Exception: self.ai_status.set('НЕ ДОСТУПЕН','Запусти Ollama и проверь Qwen 2.5 7B')
    def closeEvent(self,event):
        if self.execution_worker.state() == QProcess.ProcessState.Running:
            self.demo_autotrade_enabled = False
            self.execution_worker.write(b'{"command":"STOP"}\n')
            self.execution_worker.waitForBytesWritten(1000)
            if not self.execution_worker.waitForFinished(5000):
                QMessageBox.warning(self, "DEMO-сделка ещё выполняется", "Исполнитель не завершился за 5 секунд. Дождись закрытия текущей позиции и затем закрой HydraAI. Новые сигналы больше не отправляются.")
                event.ignore()
                return
        if self.observer.state()==QProcess.ProcessState.Running:
            self.observer.terminate(); self.observer.waitForFinished(4000)
        event.accept()

def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "logo.ico")))

    w = HydraWindow()
    w.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "logo.ico")))
    w.show()

    return app.exec()


if __name__ == "__main__":
    try:
        with process_lock(BASE / ".hydra-v7-app.lock"):
            sys.exit(main())
    except OSError as exc:
        sys.exit(f"HydraAI V7 is open or installation is in progress: {exc}")
