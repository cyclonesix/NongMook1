from flask import Flask, render_template_string, request, redirect, url_for, flash, Response
import os
import requests
import io
import csv
from datetime import date, timedelta

app = Flask(__name__)
app.secret_key = "enterprise_wms_secret_key_turso_v3"

TURSO_DATABASE_URL = os.environ.get("TURSO_DATABASE_URL", "")
TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "")

def get_http_url():
    url = TURSO_DATABASE_URL.strip()
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    elif not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    return url.rstrip("/") + "/v2/pipeline"

def execute_query(sql, args=None):
    if args is None:
        args = []
    
    formatted_args = []
    for arg in args:
        if arg is None:
            formatted_args.append({"type": "null"})
        elif isinstance(arg, int):
            formatted_args.append({"type": "integer", "value": str(arg)})
        elif isinstance(arg, float):
            formatted_args.append({"type": "float", "value": arg})
        else:
            formatted_args.append({"type": "text", "value": str(arg)})
            
    payload = {
        "requests": [
            {
                "type": "execute",
                "stmt": {
                    "sql": sql,
                    "args": formatted_args
                }
            },
            {"type": "close"}
        ]
    }
    
    headers = {
        "Authorization": f"Bearer {TURSO_AUTH_TOKEN}",
        "Content-Type": "application/json"
    }
    
    res = requests.post(get_http_url(), json=payload, headers=headers, timeout=10)
    data = res.json()
    
    result_data = data.get("results", [{}])[0]
    if result_data.get("type") == "error":
        raise Exception(result_data.get("error", {}).get("message", "Database Error"))
        
    response_obj = result_data.get("response", {}).get("result", {})
    cols = [c["name"] for c in response_obj.get("cols", [])]
    rows = []
    for r in response_obj.get("rows", []):
        row_dict = {}
        for col_name, val_obj in zip(cols, r):
            v_type = val_obj.get("type")
            v_val = val_obj.get("value")
            if v_type == "integer":
                row_dict[col_name] = int(v_val)
            elif v_type == "float":
                row_dict[col_name] = float(v_val)
            elif v_type == "null":
                row_dict[col_name] = None
            else:
                row_dict[col_name] = v_val
        rows.append(row_dict)
        
    return rows

def init_db():
    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        return
    try:
        execute_query("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            )
        """)
        execute_query("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT UNIQUE,
                name TEXT NOT NULL UNIQUE,
                category_id INTEGER,
                quantity INTEGER NOT NULL DEFAULT 0,
                min_stock INTEGER NOT NULL DEFAULT 10,
                unit TEXT NOT NULL DEFAULT 'ชิ้น',
                FOREIGN KEY (category_id) REFERENCES categories (id)
            )
        """)
        execute_query("""
            CREATE TABLE IF NOT EXISTS stock_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER,
                action_type TEXT NOT NULL,
                amount INTEGER NOT NULL,
                performed_by TEXT NOT NULL DEFAULT 'พนักงาน',
                note TEXT,
                log_date TEXT NOT NULL,
                log_time TEXT NOT NULL,
                FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE SET NULL
            )
        """)
        
        default_categories = ['อุปกรณ์ทั่วไป', 'วัตถุดิบ / พัสดุ', 'เครื่องเขียน', 'อุปกรณ์ไฟฟ้า / IT', 'บรรจุภัณฑ์']
        for cat in default_categories:
            execute_query("INSERT OR IGNORE INTO categories (name) VALUES (?)", [cat])
            
        execute_query("UPDATE items SET min_stock = 10 WHERE min_stock < 10")
    except Exception as e:
        print("Init DB Error:", e)

try:
    init_db()
except:
    pass

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="th">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Enterprise Inventory Management - ระบบบริหารจัดการสต็อก</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link href="https://fonts.googleapis.com/css2?family=Prompt:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <script src="https://unpkg.com/html5-qrcode" type="text/javascript"></script>
    <style>
        body { font-family: 'Prompt', sans-serif; }
    </style>
</head>
<body class="bg-slate-50 text-slate-800 min-h-screen flex flex-col">

    <header class="bg-slate-900 text-white shadow-lg sticky top-0 z-50">
        <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div class="flex items-center justify-between h-16">
                <div class="flex items-center gap-3">
                    <div class="bg-blue-600 p-2 rounded-lg text-white">
                        <i class="fa-solid fa-boxes-stacked text-xl"></i>
                    </div>
                    <div>
                        <div class="font-bold text-lg leading-tight tracking-wide">SMUK STOCK PRO</div>
                        <div class="text-xs text-slate-400 font-normal">ระบบสต็อกสินค้า + สแกนบาร์โค้ด & Export Excel</div>
                    </div>
                </div>

                <nav class="flex space-x-1 bg-slate-800 p-1.5 rounded-xl border border-slate-700">
                    <button onclick="switchTab('inventory-tab', this)" class="tab-btn active px-3.5 py-2 rounded-lg text-sm font-medium transition-all duration-200 bg-blue-600 text-white shadow-sm flex items-center gap-1.5">
                        <i class="fa-solid fa-table-list"></i>
                        <span class="hidden sm:inline">รายการสินค้า</span>
                    </button>
                    <button onclick="switchTab('logs-tab', this)" class="tab-btn px-3.5 py-2 rounded-lg text-sm font-medium transition-all duration-200 text-slate-300 hover:text-white flex items-center gap-1.5">
                        <i class="fa-solid fa-clock-rotate-left"></i>
                        <span class="hidden sm:inline">ประวัติ</span>
                    </button>
                    <button onclick="switchTab('category-tab', this)" class="tab-btn px-3.5 py-2 rounded-lg text-sm font-medium transition-all duration-200 text-slate-300 hover:text-white flex items-center gap-1.5">
                        <i class="fa-solid fa-tags"></i>
                        <span class="hidden sm:inline">หมวดหมู่</span>
                    </button>
                </nav>
            </div>
        </div>
    </header>

    <main class="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">

        {% with messages = get_flashed_messages() %}
          {% if messages %}
            {% for message in messages %}
              <div class="p-4 rounded-xl shadow-sm border font-medium flex items-center justify-between {% if '⚠️' in message or '❌' in message %}bg-red-50 text-red-700 border-red-200{% elif '🗑️' in message %}bg-amber-50 text-amber-800 border-amber-200{% else %}bg-emerald-50 text-emerald-700 border-emerald-200{% endif %}">
                <span>{{ message }}</span>
                <button onclick="this.parentElement.remove()" class="text-slate-400 hover:text-slate-600"><i class="fa-solid fa-xmark"></i></button>
              </div>
            {% endfor %}
          {% endif %}
        {% endwith %}

        <section class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-3">
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">จำนวน SKU</span>
                <div class="text-2xl font-bold text-slate-900 mt-2">{{ stats.total_sku }} <span class="text-xs font-normal text-slate-500">รายการ</span></div>
            </div>
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">สต็อกรวม</span>
                <div class="text-2xl font-bold text-blue-600 mt-2">{{ stats.total_qty }} <span class="text-xs font-normal text-slate-500">ชิ้น</span></div>
            </div>
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">มีจำนวนมาก (>100)</span>
                <div class="text-2xl font-bold text-indigo-600 mt-2">{{ stats.high_stock }} <span class="text-xs font-normal text-slate-500">รายการ</span></div>
            </div>
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">ใกล้หมด (≤10)</span>
                <div class="text-2xl font-bold text-amber-500 mt-2">{{ stats.low_stock }} <span class="text-xs font-normal text-slate-500">รายการ</span></div>
            </div>
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">สินค้าหมด</span>
                <div class="text-2xl font-bold text-red-500 mt-2">{{ stats.out_stock }} <span class="text-xs font-normal text-slate-500">รายการ</span></div>
            </div>
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">เบิกวันนี้</span>
                <div class="text-2xl font-bold text-rose-600 mt-2">{{ stats.used_today }} <span class="text-xs font-normal text-slate-500">ชิ้น</span></div>
            </div>
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col justify-between">
                <span class="text-xs font-semibold uppercase text-slate-500">เติมวันนี้</span>
                <div class="text-2xl font-bold text-emerald-600 mt-2">{{ stats.restock_today }} <span class="text-xs font-normal text-slate-500">ชิ้น</span></div>
            </div>
        </section>

        <div id="inventory-tab" class="tab-content block space-y-6">
            <div class="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col lg:flex-row gap-3 items-center justify-between">
                <form method="GET" action="/" class="flex flex-wrap gap-2 w-full lg:w-auto flex-1">
                    <div class="relative flex-1 min-w-[180px]">
                        <i class="fa-solid fa-magnifying-glass absolute left-3.5 top-3.5 text-slate-400 text-sm"></i>
                        <input type="text" id="main-search-input" name="q" value="{{ search_q }}" placeholder="ค้นหาชื่อสินค้า หรือ SKU..." 
                               class="w-full pl-9 pr-4 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500">
                    </div>
                    <select name="category" class="text-sm bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 focus:bg-white focus:outline-none">
                        <option value="">ทุกหมวดหมู่</option>
                        {% for cat in categories %}
                            <option value="{{ cat.id }}" {% if cat_filter == cat.id|string %}selected{% endif %}>{{ cat.name }}</option>
                        {% endfor %}
                    </select>
                    <select name="status" class="text-sm bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 focus:bg-white focus:outline-none">
                        <option value="">ทุกสถานะ</option>
                        <option value="high" {% if status_filter == 'high' %}selected{% endif %}>เฉพาะมีจำนวนมาก (>100)</option>
                        <option value="low" {% if status_filter == 'low' %}selected{% endif %}>เฉพาะสินค้าใกล้หมด (≤10)</option>
                        <option value="out" {% if status_filter == 'out' %}selected{% endif %}>เฉพาะสินค้าหมด (0)</option>
                    </select>
                    <button type="submit" class="px-3.5 py-2 bg-slate-800 text-white rounded-xl text-sm font-medium hover:bg-slate-700"><i class="fa-solid fa-filter mr-1"></i> กรอง</button>
                    {% if search_q or cat_filter or status_filter %}
                        <a href="/" class="px-3 py-2 bg-slate-100 text-slate-600 rounded-xl text-sm hover:bg-slate-200 flex items-center">ล้างค้นหา</a>
                    {% endif %}
                </form>

                <div class="flex flex-wrap gap-2 w-full lg:w-auto justify-end">
                    <button onclick="openScannerModal()" class="px-3.5 py-2 bg-purple-600 hover:bg-purple-700 text-white rounded-xl text-sm font-semibold shadow-sm flex items-center gap-1.5">
                        <i class="fa-solid fa-barcode"></i> <span>สแกนบาร์โค้ด</span>
                    </button>

                    <div class="relative inline-block text-left group">
                        <button class="px-3.5 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-sm font-semibold shadow-sm flex items-center gap-1.5">
                            <i class="fa-solid fa-file-excel"></i> <span>Export Excel</span> <i class="fa-solid fa-chevron-down text-xs"></i>
                        </button>
                        <div class="hidden group-hover:block absolute right-0 mt-1 w-48 bg-white border border-slate-200 rounded-xl shadow-lg z-20 py-1">
                            <a href="/export_items_csv" class="block px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"><i class="fa-solid fa-boxes-stacked mr-1.5 text-emerald-600"></i> โหลดสต็อกทั้งหมด</a>
                            <a href="/export_logs_csv" class="block px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"><i class="fa-solid fa-clock-rotate-left mr-1.5 text-blue-600"></i> โหลดประวัติเบิก-จ่าย</a>
                        </div>
                    </div>

                    <button onclick="document.getElementById('modal-add-item').classList.remove('hidden')" class="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-sm font-semibold shadow-sm flex items-center gap-1.5 whitespace-nowrap">
                        <i class="fa-solid fa-plus"></i> เพิ่มสินค้า
                    </button>
                </div>
            </div>

            <div class="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <thead>
                            <tr class="bg-slate-50/80 border-b border-slate-200 text-xs font-semibold text-slate-500 uppercase tracking-wider">
                                <th class="py-3.5 px-4">รหัส / สินค้า</th>
                                <th class="py-3.5 px-3">หมวดหมู่</th>
                                <th class="py-3.5 px-3 text-center">สถานะ</th>
                                <th class="py-3.5 px-3 text-center">คงเหลือ</th>
                                <th class="py-3.5 px-3 text-center">สรุปวันนี้</th>
                                <th class="py-3.5 px-3 text-center">สรุปเมื่อวาน</th>
                                <th class="py-3.5 px-4 text-center">จัดการ</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-slate-100 text-sm">
                            {% for item in items %}
                            <tr class="hover:bg-slate-50/70 transition-colors duration-150">
                                <td class="py-3 px-4">
                                    <div class="font-medium text-slate-900">{{ item.name }}</div>
                                    <div class="text-xs font-mono text-slate-400 mt-0.5">{{ item.sku or 'SKU-NONE' }}</div>
                                </td>
                                <td class="py-3 px-3">
                                    <span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-700">
                                        {{ item.category_name or 'ทั่วไป' }}
                                    </span>
                                </td>
                                <td class="py-3 px-3 text-center">
                                    {% if item.quantity == 0 %}
                                        <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-red-50 text-red-600 border border-red-100">
                                            <span class="w-1.5 h-1.5 rounded-full bg-red-500"></span> สินค้าหมด
                                        </span>
                                    {% elif item.quantity <= item.min_stock %}
                                        <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-amber-50 text-amber-600 border border-amber-100">
                                            <span class="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse"></span> ใกล้หมด (≤{{ item.min_stock }})
                                        </span>
                                    {% elif item.quantity > 100 %}
                                        <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-indigo-50 text-indigo-600 border border-indigo-100">
                                            <span class="w-1.5 h-1.5 rounded-full bg-indigo-500"></span> มีจำนวนมาก (>100)
                                        </span>
                                    {% else %}
                                        <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-50 text-emerald-600 border border-emerald-100">
                                            <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span> ปกติ
                                        </span>
                                    {% endif %}
                                </td>
                                <td class="py-3 px-3 text-center">
                                    <span class="text-base font-bold {% if item.quantity == 0 %}text-red-600{% elif item.quantity <= item.min_stock %}text-amber-600{% elif item.quantity > 100 %}text-indigo-600{% else %}text-slate-800{% endif %}">
                                        {{ item.quantity }}
                                    </span>
                                    <span class="text-xs text-slate-400 ml-0.5">{{ item.unit }}</span>
                                </td>
                                <td class="py-3 px-3 text-center">
                                    <div class="text-xs space-y-0.5">
                                        <div class="text-rose-600 font-medium">เบิก: -{{ item.used_today }}</div>
                                        <div class="text-emerald-600 font-medium">เติม: +{{ item.restock_today }}</div>
                                    </div>
                                </td>
                                <td class="py-3 px-3 text-center">
                                    <div class="text-xs space-y-0.5 text-slate-500">
                                        <div>เบิก: -{{ item.used_yesterday }}</div>
                                        <div>เติม: +{{ item.restock_yesterday }}</div>
                                    </div>
                                </td>
                                <td class="py-3 px-4 text-center">
                                    <div class="flex items-center justify-center gap-1.5">
                                        <button onclick="openActionModal('use', '{{ item.id }}', '{{ item.name }}', {{ item.quantity }}, '{{ item.unit }}')" 
                                                class="px-2.5 py-1.5 bg-rose-50 text-rose-700 hover:bg-rose-100 border border-rose-200 rounded-lg text-xs font-semibold flex items-center gap-1 transition" title="เบิกของ">
                                            <i class="fa-solid fa-arrow-up-from-bracket"></i> เบิก
                                        </button>
                                        <button onclick="openActionModal('restock', '{{ item.id }}', '{{ item.name }}', {{ item.quantity }}, '{{ item.unit }}')" 
                                                class="px-2.5 py-1.5 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 border border-emerald-200 rounded-lg text-xs font-semibold flex items-center gap-1 transition" title="เติมสต็อก">
                                            <i class="fa-solid fa-boxes-packing"></i> เติม
                                        </button>
                                        <button onclick="openDeleteModal('{{ item.id }}', '{{ item.name }}')" 
                                                class="px-2 py-1.5 bg-slate-100 text-slate-500 hover:bg-red-50 hover:text-red-600 hover:border-red-200 border border-slate-200 rounded-lg text-xs transition" title="ลบสินค้านี้">
                                            <i class="fa-solid fa-trash-can"></i>
                                        </button>
                                    </div>
                                </td>
                            </tr>
                            {% else %}
                            <tr>
                                <td colspan="7" class="py-12 text-center text-slate-400 font-normal">
                                    <i class="fa-solid fa-box-open text-4xl mb-2 text-slate-300 block"></i>
                                    ไม่พบรายการสินค้าตามเงื่อนไขที่ค้นหา
                                </td>
                            </tr>
                            {% endfor %}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <div id="logs-tab" class="tab-content hidden space-y-4">
            <div class="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm">
                <div class="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 mb-4">
                    <div>
                        <h3 class="text-base font-bold text-slate-900">📋 บันทึกประวัติการเบิก-เติมทั้งหมด (Audit Trail)</h3>
                        <p class="text-xs text-slate-500">บันทึกเวลา ผู้ทำรายการ และเหตุผลอย่างละเอียด</p>
                    </div>
                    <a href="/export_logs_csv" class="px-3.5 py-2 bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 rounded-xl text-xs font-semibold flex items-center gap-1.5">
                        <i class="fa-solid fa-download"></i> ดาวน์โหลดประวัติเป็น Excel (.csv)
                    </a>
                </div>

                <div class="overflow-x-auto">
                    <table class="w-full text-left border-collapse">
                        <thead>
                            <tr class="bg-slate-50 border-b border-slate-200 text-xs font-semibold text-slate-500 uppercase">
                                <th class="py-3 px-4">วัน / เวลา</th>
                                <th class="py-3 px-4">สินค้า (SKU)</th>
                                <th class="py-3 px-3 text-center">ประเภท</th>
                                <th class="py-3 px-3 text-right">จำนวน</th>
                                <th class="py-3 px-4">ผู้ทำรายการ</th>
                                <th class="py-3 px-4">หมายเหตุ</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-slate-100 text-sm">
                            {% for log in recent_logs %}
                            <tr class="hover:bg-slate-50/50">
                                <td class="py-3 px-4 text-xs font-mono text-slate-500">
                                    {{ log.log_date }} <span class="text-slate-400">{{ log.log_time }}</span>
                                </td>
                                <td class="py-3 px-4">
                                    <div class="font-medium text-slate-800">{{ log.item_name }}</div>
                                    <div class="text-xs text-slate-400 font-mono">{{ log.item_sku or '-' }}</div>
                                </td>
                                <td class="py-3 px-3 text-center">
                                    {% if log.action_type == 'USE' %}
                                        <span class="inline-flex px-2.5 py-0.5 rounded-full text-xs font-bold bg-rose-50 text-rose-600 border border-rose-100">เบิกออก</span>
                                    {% elif log.action_type == 'RESTOCK' %}
                                        <span class="inline-flex px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-50 text-emerald-600 border border-emerald-100">เติมเข้า</span>
                                    {% elif log.action_type == 'DELETE' %}
                                        <span class="inline-flex px-2.5 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-600 border border-slate-200">ลบสินค้า</span>
                                    {% endif %}
                                </td>
                                <td class="py-3 px-3 text-right font-bold {% if log.action_type == 'USE' %}text-rose-600{% elif log.action_type == 'RESTOCK' %}text-emerald-600{% else %}text-slate-400{% endif %}">
                                    {% if log.action_type == 'USE' %}-{{ log.amount }} {{ log.unit }}{% elif log.action_type == 'RESTOCK' %}+{{ log.amount }} {{ log.unit }}{% else %}-{% endif %}
                                </td>
                                <td class="py-3 px-4 text-xs font-medium text-slate-700">
                                    <i class="fa-solid fa-user-circle text-slate-400 mr-1"></i> {{ log.performed_by }}
                                </td>
                                <td class="py-3 px-4 text-xs text-slate-500">
                                    {{ log.note or '-' }}
                                </td>
                            </tr>
                            {% else %}
                            <tr>
                                <td colspan="6" class="py-8 text-center text-slate-400">ยังไม่มีข้อมูลการบันทึก</td>
                            </tr>
                            {% endfor %}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <div id="category-tab" class="tab-content hidden space-y-4">
            <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div class="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm h-fit">
                    <h3 class="text-base font-bold text-slate-900 mb-3">+ เพิ่มหมวดหมู่สินค้า</h3>
                    <form action="/add_category" method="POST" class="space-y-3">
                        <div>
                            <label class="text-xs font-medium text-slate-600 block mb-1">ชื่อหมวดหมู่</label>
                            <input type="text" name="cat_name" placeholder="เช่น อะไหล่ช่าง, สินค้าตัวอย่าง" required
                                   class="w-full px-3.5 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:ring-2 focus:ring-blue-500">
                        </div>
                        <button type="submit" class="w-full py-2 bg-slate-900 text-white rounded-xl text-sm font-medium hover:bg-slate-800">
                            บันทึกหมวดหมู่
                        </button>
                    </form>
                </div>

                <div class="md:col-span-2 bg-white p-5 rounded-2xl border border-slate-200 shadow-sm">
                    <h3 class="text-base font-bold text-slate-900 mb-3">🏷️ หมวดหมู่ทั้งหมดในระบบ</h3>
                    <div class="grid grid-cols-2 sm:grid-cols-3 gap-3">
                        {% for cat in categories %}
                        <div class="p-3 bg-slate-50 border border-slate-200 rounded-xl flex items-center justify-between">
                            <span class="text-sm font-medium text-slate-700">{{ cat.name }}</span>
                            <span class="text-xs text-slate-400 font-mono">ID: {{ cat.id }}</span>
                        </div>
                        {% endfor %}
                    </div>
                </div>
            </div>
        </div>

    </main>

    <div id="modal-scanner" class="fixed inset-0 bg-slate-900/70 backdrop-blur-sm z-50 flex items-center justify-center hidden p-4">
        <div class="bg-white rounded-3xl max-w-md w-full p-6 shadow-2xl border border-slate-100 text-center">
            <div class="flex items-center justify-between border-b border-slate-100 pb-3 mb-4">
                <div class="flex items-center gap-2 text-purple-700 font-bold text-base">
                    <i class="fa-solid fa-camera"></i> สแกนบาร์โค้ด / QR Code
                </div>
                <button onclick="closeScannerModal()" class="text-slate-400 hover:text-slate-600">
                    <i class="fa-solid fa-xmark text-lg"></i>
                </button>
            </div>

            <p class="text-xs text-slate-500 mb-3">หันกล้องมือถือหรือเว็บแคมไปที่บาร์โค้ดของสินค้า</p>
            <div id="qr-reader" class="w-full rounded-2xl overflow-hidden border border-slate-200 bg-slate-900 min-h-[260px] flex items-center justify-center text-white"></div>
            <div id="scanner-result" class="mt-3 text-sm font-semibold text-purple-700 hidden">
                กำลังค้นหา: <span id="scanned-sku" class="font-mono"></span>
            </div>

            <button onclick="closeScannerModal()" class="mt-4 w-full py-2.5 bg-slate-100 text-slate-600 rounded-xl text-sm font-semibold hover:bg-slate-200">
                ปิดหน้าต่างสแกน
            </button>
        </div>
    </div>

    <div id="modal-add-item" class="fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center hidden p-4">
        <div class="bg-white rounded-2xl max-w-lg w-full p-6 shadow-2xl border border-slate-100">
            <div class="flex items-center justify-between border-b border-slate-100 pb-3 mb-4">
                <h3 class="text-lg font-bold text-slate-900">📦 เพิ่มรายการสินค้าใหม่</h3>
                <button onclick="document.getElementById('modal-add-item').classList.add('hidden')" class="text-slate-400 hover:text-slate-600">
                    <i class="fa-solid fa-xmark text-lg"></i>
                </button>
            </div>
            
            <form action="/add_item" method="POST" class="space-y-4">
                <div class="grid grid-cols-2 gap-3">
                    <div>
                        <label class="text-xs font-semibold text-slate-600 block mb-1">รหัส SKU / Barcode</label>
                        <input type="text" name="sku" placeholder="เช่น 885123456789 หรือ SKU-01" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                    </div>
                    <div>
                        <label class="text-xs font-semibold text-slate-600 block mb-1">หมวดหมู่</label>
                        <select name="category_id" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                            <option value="">-- เลือกหมวดหมู่ --</option>
                            {% for cat in categories %}
                                <option value="{{ cat.id }}">{{ cat.name }}</option>
                            {% endfor %}
                        </select>
                    </div>
                </div>

                <div>
                    <label class="text-xs font-semibold text-slate-600 block mb-1">ชื่อสินค้า <span class="text-rose-500">*</span></label>
                    <input type="text" name="name" placeholder="เช่น กล่องพัสดุ เบอร์ 0" required class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                </div>

                <div class="grid grid-cols-3 gap-3">
                    <div>
                        <label class="text-xs font-semibold text-slate-600 block mb-1">จำนวนเริ่มต้น</label>
                        <input type="number" name="quantity" value="0" min="0" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                    </div>
                    <div>
                        <label class="text-xs font-semibold text-slate-600 block mb-1">จุดเตือนสต็อกต่ำ (Min)</label>
                        <input type="number" name="min_stock" value="10" min="1" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                    </div>
                    <div>
                        <label class="text-xs font-semibold text-slate-600 block mb-1">หน่วยนับ</label>
                        <input type="text" name="unit" value="ชิ้น" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                    </div>
                </div>

                <div>
                    <label class="text-xs font-semibold text-slate-600 block mb-1">ผู้บันทึก</label>
                    <input type="text" name="performer" value="ผู้ดูแลระบบ" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                </div>

                <div class="flex gap-2 pt-2">
                    <button type="button" onclick="document.getElementById('modal-add-item').classList.add('hidden')" class="w-1/2 py-2.5 bg-slate-100 text-slate-600 rounded-xl text-sm font-semibold hover:bg-slate-200">ยกเลิก</button>
                    <button type="submit" class="w-1/2 py-2.5 bg-blue-600 text-white rounded-xl text-sm font-semibold hover:bg-blue-700">ยืนยันบันทึก</button>
                </div>
            </form>
        </div>
    </div>

    <div id="modal-action" class="fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center hidden p-4">
        <div class="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-100">
            <div class="flex items-center justify-between border-b border-slate-100 pb-3 mb-4">
                <h3 id="action-title" class="text-lg font-bold text-slate-900">จัดการสต็อก</h3>
                <button onclick="document.getElementById('modal-action').classList.add('hidden')" class="text-slate-400 hover:text-slate-600">
                    <i class="fa-solid fa-xmark text-lg"></i>
                </button>
            </div>
            
            <form id="action-form" method="POST" class="space-y-4">
                <div class="p-3 bg-slate-50 rounded-xl border border-slate-200 text-sm">
                    <div class="font-medium text-slate-800" id="action-item-name">-</div>
                    <div class="text-xs text-slate-500 mt-1" id="action-current-qty">คงเหลือปัจจุบัน: 0</div>
                </div>

                <div>
                    <label class="text-xs font-semibold text-slate-600 block mb-1">จำนวนที่ทำรายการ <span id="action-unit"></span> <span class="text-rose-500">*</span></label>
                    <input type="number" name="amount" id="action-amount" value="1" min="1" required class="w-full px-3 py-2.5 text-base font-bold bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:ring-2 focus:ring-blue-500">
                </div>

                <div>
                    <label class="text-xs font-semibold text-slate-600 block mb-1">ผู้ทำรายการ (ชื่อพนักงาน / แผนก) <span class="text-rose-500">*</span></label>
                    <input type="text" name="performer" placeholder="เช่น ช่างเอก, ฝ่ายจัดส่ง" required class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                </div>

                <div>
                    <label class="text-xs font-semibold text-slate-600 block mb-1">เหตุผล / หมายเหตุ</label>
                    <input type="text" name="note" placeholder="เช่น เบิกไปติดตั้งไซต์งาน, รับของเข้าโกดัง" class="w-full px-3 py-2 text-sm bg-slate-50 border border-slate-200 rounded-xl focus:bg-white">
                </div>

                <div class="flex gap-2 pt-2">
                    <button type="button" onclick="document.getElementById('modal-action').classList.add('hidden')" class="w-1/2 py-2.5 bg-slate-100 text-slate-600 rounded-xl text-sm font-semibold hover:bg-slate-200">ยกเลิก</button>
                    <button type="submit" id="action-submit-btn" class="w-1/2 py-2.5 text-white rounded-xl text-sm font-semibold">ยืนยัน</button>
                </div>
            </form>
        </div>
    </div>

    <div id="modal-delete" class="fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center hidden p-4">
        <div class="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-100 text-center">
            <div class="w-14 h-14 bg-red-100 text-red-600 rounded-full flex items-center justify-center mx-auto mb-4 text-2xl">
                <i class="fa-solid fa-triangle-exclamation"></i>
            </div>
            <h3 class="text-lg font-bold text-slate-900 mb-2">ยืนยันการลบสินค้า</h3>
            <p class="text-sm text-slate-500 mb-5">
                คุณแน่ใจหรือไม่ว่าต้องการลบรายการ <br><strong id="delete-item-name" class="text-slate-800 text-base"></strong><br>
                ออกจากระบบอย่างถาวร?
            </p>
            <form id="delete-form" method="POST" class="flex gap-2">
                <button type="button" onclick="document.getElementById('modal-delete').classList.add('hidden')" class="w-1/2 py-2.5 bg-slate-100 text-slate-600 rounded-xl text-sm font-semibold hover:bg-slate-200">ยกเลิก</button>
                <button type="submit" class="w-1/2 py-2.5 bg-red-600 text-white rounded-xl text-sm font-semibold hover:bg-red-700">ยืนยันการลบ</button>
            </form>
        </div>
    </div>

    <script>
        function switchTab(tabId, btn) {
            document.querySelectorAll('.tab-content').forEach(el => el.classList.add('hidden'));
            document.querySelectorAll('.tab-btn').forEach(el => {
                el.classList.remove('bg-blue-600', 'text-white', 'shadow-sm');
                el.classList.add('text-slate-300');
            });
            
            document.getElementById(tabId).classList.remove('hidden');
            btn.classList.add('bg-blue-600', 'text-white', 'shadow-sm');
            btn.classList.remove('text-slate-300');
        }

        function openActionModal(type, itemId, itemName, currentQty, unit) {
            const modal = document.getElementById('modal-action');
            const form = document.getElementById('action-form');
            const title = document.getElementById('action-title');
            const submitBtn = document.getElementById('action-submit-btn');
            const amountInput = document.getElementById('action-amount');
            
            document.getElementById('action-item-name').innerText = itemName;
            document.getElementById('action-current-qty').innerText = `คงเหลือปัจจุบัน: ${currentQty} ${unit}`;
            document.getElementById('action-unit').innerText = `(${unit})`;
            
            if (type === 'use') {
                title.innerHTML = '<i class="fa-solid fa-arrow-up-from-bracket text-rose-500 mr-2"></i> เบิกสินค้าออกจากสต็อก';
                form.action = `/use_stock/${itemId}`;
                submitBtn.className = 'w-1/2 py-2.5 bg-rose-600 hover:bg-rose-700 text-white rounded-xl text-sm font-semibold';
                submitBtn.innerText = 'ยืนยันเบิกออก';
                amountInput.max = currentQty;
            } else {
                title.innerHTML = '<i class="fa-solid fa-boxes-packing text-emerald-500 mr-2"></i> รับสินค้าเข้าสต็อก (เติมของ)';
                form.action = `/restock/${itemId}`;
                submitBtn.className = 'w-1/2 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-sm font-semibold';
                submitBtn.innerText = 'ยืนยันเติมของ';
                amountInput.removeAttribute('max');
            }
            
            amountInput.value = 1;
            modal.classList.remove('hidden');
        }

        function openDeleteModal(itemId, itemName) {
            document.getElementById('delete-item-name').innerText = itemName;
            document.getElementById('delete-form').action = `/delete_item/${itemId}`;
            document.getElementById('modal-delete').classList.remove('hidden');
        }

        let html5QrCode = null;

        function openScannerModal() {
            document.getElementById('modal-scanner').classList.remove('hidden');
            html5QrCode = new Html5Qrcode("qr-reader");
            
            const qrCodeSuccessCallback = (decodedText, decodedResult) => {
                document.getElementById('scanner-result').classList.remove('hidden');
                document.getElementById('scanned-sku').innerText = decodedText;
                closeScannerModal();
                window.location.href = `/?q=${encodeURIComponent(decodedText)}`;
            };

            const config = { fps: 10, qrbox: { width: 250, height: 250 } };
            html5QrCode.start({ facingMode: "environment" }, config, qrCodeSuccessCallback)
                .catch(err => {
                    console.error("Camera error:", err);
                    document.getElementById('qr-reader').innerHTML = '<div class="p-4 text-xs text-rose-400">ไม่สามารถเปิดกล้องได้ กรุณาอนุญาต Permission กล้องในเบราว์เซอร์</div>';
                });
        }

        function closeScannerModal() {
            if (html5QrCode) {
                html5QrCode.stop().then(() => {
                    html5QrCode.clear();
                    document.getElementById('modal-scanner').classList.add('hidden');
                }).catch(err => {
                    document.getElementById('modal-scanner').classList.add('hidden');
                });
            } else {
                document.getElementById('modal-scanner').classList.add('hidden');
            }
        }
    </script>

</body>
</html>
"""

@app.route("/")
def index():
    if not TURSO_DATABASE_URL or not TURSO_AUTH_TOKEN:
        return "<h2 style='text-align:center;margin-top:50px;color:red;'>กรุณาตั้งค่า Environment Variables: TURSO_DATABASE_URL และ TURSO_AUTH_TOKEN ใน Vercel</h2>"
        
    today = date.today()
    yesterday = today - timedelta(days=1)
    
    today_str = today.isoformat()
    yesterday_str = yesterday.isoformat()
    
    search_q = request.args.get("q", "").strip()
    cat_filter = request.args.get("category", "").strip()
    status_filter = request.args.get("status", "").strip()
    
    categories = execute_query("SELECT * FROM categories ORDER BY name ASC")
    
    base_query = """
        SELECT 
            i.id, 
            i.sku,
            i.name, 
            i.quantity,
            i.min_stock,
            i.unit,
            c.name AS category_name,
            COALESCE(SUM(CASE WHEN l.log_date = ? AND l.action_type = 'USE' THEN l.amount ELSE 0 END), 0) AS used_today,
            COALESCE(SUM(CASE WHEN l.log_date = ? AND l.action_type = 'RESTOCK' THEN l.amount ELSE 0 END), 0) AS restock_today,
            COALESCE(SUM(CASE WHEN l.log_date = ? AND l.action_type = 'USE' THEN l.amount ELSE 0 END), 0) AS used_yesterday,
            COALESCE(SUM(CASE WHEN l.log_date = ? AND l.action_type = 'RESTOCK' THEN l.amount ELSE 0 END), 0) AS restock_yesterday
        FROM items i
        LEFT JOIN categories c ON i.category_id = c.id
        LEFT JOIN stock_logs l ON i.id = l.item_id
    """
    
    params = [today_str, today_str, yesterday_str, yesterday_str]
    where_clauses = []
    
    if search_q:
        where_clauses.append("(i.name LIKE ? OR i.sku LIKE ?)")
        params.extend([f"%{search_q}%", f"%{search_q}%"])
    if cat_filter:
        where_clauses.append("i.category_id = ?")
        params.append(int(cat_filter))
        
    if where_clauses:
        base_query += " WHERE " + " AND ".join(where_clauses)
        
    base_query += " GROUP BY i.id ORDER BY i.id DESC"
    
    raw_items = execute_query(base_query, params)
    
    items = []
    total_sku_count = len(raw_items)
    low_stock_count = 0
    out_stock_count = 0
    high_stock_count = 0
    total_qty_sum = 0
    
    for it in raw_items:
        total_qty_sum += it["quantity"]
        if it["quantity"] == 0:
            out_stock_count += 1
        elif it["quantity"] <= it["min_stock"]:
            low_stock_count += 1
        elif it["quantity"] > 100:
            high_stock_count += 1
            
        if status_filter == "low" and (it["quantity"] > it["min_stock"] or it["quantity"] == 0):
            continue
        elif status_filter == "out" and it["quantity"] != 0:
            continue
        elif status_filter == "high" and it["quantity"] <= 100:
            continue
            
        items.append(it)

    query_logs = """
        SELECT 
            l.id,
            COALESCE(i.name, '(สินค้าถูกลบออกจากระบบ)') AS item_name,
            COALESCE(i.sku, '-') AS item_sku,
            COALESCE(i.unit, 'ชิ้น') AS unit,
            l.action_type,
            l.amount,
            l.performed_by,
            l.note,
            l.log_date,
            l.log_time
        FROM stock_logs l
        LEFT JOIN items i ON l.item_id = i.id
        ORDER BY l.id DESC
        LIMIT 100
    """
    recent_logs = execute_query(query_logs)
    
    today_summary = execute_query("""
        SELECT 
            COALESCE(SUM(CASE WHEN action_type = 'USE' THEN amount ELSE 0 END), 0) AS total_used,
            COALESCE(SUM(CASE WHEN action_type = 'RESTOCK' THEN amount ELSE 0 END), 0) AS total_restock
        FROM stock_logs 
        WHERE log_date = ?
    """, [today_str])
    
    t_used = today_summary[0]["total_used"] if today_summary else 0
    t_restock = today_summary[0]["total_restock"] if today_summary else 0
    
    stats = {
        "total_sku": total_sku_count,
        "total_qty": total_qty_sum,
        "low_stock": low_stock_count,
        "out_stock": out_stock_count,
        "high_stock": high_stock_count,
        "used_today": t_used,
        "restock_today": t_restock
    }
    
    return render_template_string(
        HTML_TEMPLATE, 
        items=items, 
        categories=categories,
        recent_logs=recent_logs,
        today=today_str, 
        yesterday=yesterday_str,
        stats=stats,
        search_q=search_q,
        cat_filter=cat_filter,
        status_filter=status_filter
    )

@app.route("/add_item", methods=["POST"])
def add_item():
    sku = request.form.get("sku", "").strip().upper()
    name = request.form.get("name", "").strip()
    category_id = request.form.get("category_id")
    unit = request.form.get("unit", "ชิ้น").strip() or "ชิ้น"
    
    qty_str = request.form.get("quantity", "0").strip()
    qty = int(qty_str) if qty_str.isdigit() else 0
    
    min_stock_str = request.form.get("min_stock", "10").strip()
    min_stock = int(min_stock_str) if min_stock_str.isdigit() else 10
    
    performer = request.form.get("performer", "").strip() or "ผู้ดูแลระบบ"

    if name:
        try:
            if not sku:
                count_res = execute_query("SELECT COUNT(*) AS cnt FROM items")
                cnt = count_res[0]["cnt"] if count_res else 0
                sku = f"SKU-{date.today().strftime('%y%m')}-{cnt + 101}"
            
            cat_val = int(category_id) if category_id else None
            execute_query(
                "INSERT INTO items (sku, name, category_id, quantity, min_stock, unit) VALUES (?, ?, ?, ?, ?, ?)",
                [sku, name, cat_val, qty, min_stock, unit]
            )
            
            if qty > 0:
                item_rows = execute_query("SELECT id FROM items WHERE sku = ?", [sku])
                if item_rows:
                    item_id = item_rows[0]["id"]
                    today_str = date.today().isoformat()
                    execute_query(
                        "INSERT INTO stock_logs (item_id, action_type, amount, performed_by, note, log_date, log_time) VALUES (?, 'RESTOCK', ?, ?, 'เพิ่มสินค้าเข้าระบบเริ่มต้น', ?, strftime('%H:%M:%S', 'now', 'localtime'))",
                        [item_id, qty, performer, today_str]
                    )
            flash("✅ เพิ่มสินค้าใหม่เข้าสู่ระบบเรียบร้อย")
        except Exception as e:
            flash(f"⚠️ เกิดข้อผิดพลาด: รหัส SKU หรือชื่อสินค้านี้อาจมีอยู่ในระบบแล้ว ({str(e)})")
    return redirect(url_for("index"))

@app.route("/use_stock/<int:item_id>", methods=["POST"])
def use_stock(item_id):
    amount_str = request.form.get("amount", "0").strip()
    amount = int(amount_str) if amount_str.isdigit() else 0
    performer = request.form.get("performer", "").strip() or "พนักงาน"
    note = request.form.get("note", "").strip() or "เบิกไปใช้งานทั่วไป"
    today_str = date.today().isoformat()
    
    if amount > 0:
        item_rows = execute_query("SELECT quantity, name, min_stock FROM items WHERE id = ?", [item_id])
        if item_rows:
            item = item_rows[0]
            if item["quantity"] >= amount:
                execute_query("UPDATE items SET quantity = quantity - ? WHERE id = ?", [amount, item_id])
                execute_query(
                    "INSERT INTO stock_logs (item_id, action_type, amount, performed_by, note, log_date, log_time) VALUES (?, 'USE', ?, ?, ?, ?, strftime('%H:%M:%S', 'now', 'localtime'))", 
                    [item_id, amount, performer, note, today_str]
                )
                flash(f"✅ บันทึกเบิก '{item['name']}' จำนวน {amount} เรียบร้อย")
            else:
                flash(f"❌ ไม่สามารถเบิกได้: สินค้าคงเหลือไม่เพียงพอ (เหลือ {item['quantity']})")
    return redirect(url_for("index"))

@app.route("/restock/<int:item_id>", methods=["POST"])
def restock(item_id):
    amount_str = request.form.get("amount", "0").strip()
    amount = int(amount_str) if amount_str.isdigit() else 0
    performer = request.form.get("performer", "").strip() or "ฝ่ายคลัง/จัดซื้อ"
    note = request.form.get("note", "").strip() or "รับของเข้าสต็อก"
    today_str = date.today().isoformat()
    
    if amount > 0:
        item_rows = execute_query("SELECT name FROM items WHERE id = ?", [item_id])
        if item_rows:
            item = item_rows[0]
            execute_query("UPDATE items SET quantity = quantity + ? WHERE id = ?", [amount, item_id])
            execute_query(
                "INSERT INTO stock_logs (item_id, action_type, amount, performed_by, note, log_date, log_time) VALUES (?, 'RESTOCK', ?, ?, ?, ?, strftime('%H:%M:%S', 'now', 'localtime'))", 
                [item_id, amount, performer, note, today_str]
            )
            flash(f"✅ เติมสต็อก '{item['name']}' จำนวน {amount} เรียบร้อย")
    return redirect(url_for("index"))

@app.route("/delete_item/<int:item_id>", methods=["POST"])
def delete_item(item_id):
    item_rows = execute_query("SELECT name FROM items WHERE id = ?", [item_id])
    if item_rows:
        item_name = item_rows[0]["name"]
        today_str = date.today().isoformat()
        execute_query(
            "INSERT INTO stock_logs (item_id, action_type, amount, performed_by, note, log_date, log_time) VALUES (NULL, 'DELETE', 0, 'ผู้ดูแลระบบ', ?, ?, strftime('%H:%M:%S', 'now', 'localtime'))",
            [f"ลบสินค้าถาวร: {item_name}", today_str]
        )
        execute_query("DELETE FROM items WHERE id = ?", [item_id])
        flash(f"🗑️ ลบสินค้า '{item_name}' ออกจากระบบเรียบร้อยแล้ว")
    return redirect(url_for("index"))

@app.route("/add_category", methods=["POST"])
def add_category():
    cat_name = request.form.get("cat_name", "").strip()
    if cat_name:
        try:
            execute_query("INSERT INTO categories (name) VALUES (?)", [cat_name])
            flash("✅ เพิ่มหมวดหมู่สินค้าใหม่เรียบร้อย")
        except Exception as e:
            flash(f"⚠️ หมวดหมู่นี้มีอยู่ในระบบแล้ว ({str(e)})")
    return redirect(url_for("index"))

# ================= NEW FEATURES: EXPORT TO EXCEL (CSV WITH BOM) =================

@app.route("/export_items_csv")
def export_items_csv():
    items = execute_query("""
        SELECT i.id, i.sku, i.name, c.name AS category, i.quantity, i.min_stock, i.unit
        FROM items i
        LEFT JOIN categories c ON i.category_id = c.id
        ORDER BY i.id DESC
    """)
    
    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow(["รหัสสินค้า (SKU)", "ชื่อสินค้า", "หมวดหมู่", "คงเหลือ", "จุดเตือนสต็อกต่ำ", "หน่วยนับ", "สถานะ"])
    
    for item in items:
        status = "ปกติ"
        if item["quantity"] == 0:
            status = "สินค้าหมด"
        elif item["quantity"] <= item["min_stock"]:
            status = "ใกล้หมด"
        elif item["quantity"] > 100:
            status = "มีจำนวนมาก"
            
        writer.writerow([
            item["sku"] or "-",
            item["name"],
            item["category"] or "ทั่วไป",
            item["quantity"],
            item["min_stock"],
            item["unit"],
            status
        ])
        
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=stock_inventory_{date.today().isoformat()}.csv"}
    )

@app.route("/export_logs_csv")
def export_logs_csv():
    logs = execute_query("""
        SELECT l.log_date, l.log_time, COALESCE(i.name, '(ลบแล้ว)') AS item_name, 
               COALESCE(i.sku, '-') AS sku, l.action_type, l.amount, COALESCE(i.unit, 'ชิ้น') AS unit,
               l.performed_by, l.note
        FROM stock_logs l
        LEFT JOIN items i ON l.item_id = i.id
        ORDER BY l.id DESC
    """)
    
    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow(["วันที่", "เวลา", "รหัสสินค้า", "ชื่อสินค้า", "ประเภทรายการ", "จำนวน", "หน่วยนับ", "ผู้ทำรายการ", "หมายเหตุ"])
    
    for log in logs:
        action_map = {"USE": "เบิกออก", "RESTOCK": "เติมเข้า", "DELETE": "ลบสินค้า"}
        action_text = action_map.get(log["action_type"], log["action_type"])
        
        writer.writerow([
            log["log_date"],
            log["log_time"],
            log["sku"],
            log["item_name"],
            action_text,
            log["amount"],
            log["unit"],
            log["performed_by"],
            log["note"] or "-"
        ])
        
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=stock_audit_logs_{date.today().isoformat()}.csv"}
    )

if __name__ == "__main__":
    app.run(debug=True)
