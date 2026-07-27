from flask import Blueprint, render_template, current_app, request, flash, redirect, url_for, send_file
from flask_login import login_required, current_user
from models import db, Dataset, DataItem, HasilKlasifikasi
from sqlalchemy import func
from collections import Counter
import json, os, re, io
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors

hasil_riset_bp = Blueprint('hasil_riset', __name__)


def _parse_metrics(text):
    m = {'akurasi': 0,
         'precision_pos': 0, 'recall_pos': 0, 'f1_pos': 0, 'support_pos': 0,
         'precision_neg': 0, 'recall_neg': 0, 'f1_neg': 0, 'support_neg': 0,
         'precision_neu': 0, 'recall_neu': 0, 'f1_neu': 0, 'support_neu': 0,
         'macro_f1': 0, 'weighted_f1': 0}
    if not text:
        return m
    try:
        for line in text.splitlines():
            line = line.strip()
            if 'Akurasi' in line or 'akurasi' in line:
                parts = line.split(':')
                if len(parts) > 1:
                    m['akurasi'] = float(parts[1].strip().replace('%',''))
            for key, starts in [('pos',['positive','positif']),
                                 ('neg',['negative','negatif']),
                                 ('neu',['neutral','netral'])]:
                if any(line.startswith(s) for s in starts):
                    p = line.split()
                    if len(p) >= 5:
                        m[f'precision_{key}'] = float(p[1])
                        m[f'recall_{key}']    = float(p[2])
                        m[f'f1_{key}']        = float(p[3])
                        m[f'support_{key}']   = int(p[4])
            if line.startswith('macro avg'):
                p = line.split()
                if len(p) >= 5: m['macro_f1'] = float(p[4])
            if line.startswith('weighted avg'):
                p = line.split()
                if len(p) >= 5: m['weighted_f1'] = float(p[4])
    except Exception:
        pass
    return m


# ─── Kamus terjemahan kata teknis → bahasa awam ───────────────────────────
KATA_ISU = {
    'jalan':   'akses jalan menuju lokasi',
    'rusak':   'kerusakan jalan/fasilitas',
    'sampah':  'kebersihan & pengelolaan sampah',
    'parkir':  'fasilitas & manajemen parkir',
    'tiket':   'harga tiket masuk',
    'akses':   'akses menuju lokasi',
    'antre':   'antrean pengunjung',
    'antri':   'antrean pengunjung',
    'toilet':  'fasilitas toilet',
    'mahal':   'harga yang dirasa mahal',
    'macet':   'kemacetan',
    'ombak':   'kondisi ombak',
    'ramai':   'kepadatan pengunjung',
    'horeg':   'gangguan suara (sound system berlebihan)',
    'berisik': 'kebisingan',
}
KATA_PUJIAN = {
    'bagus':   'keindahan pantai',
    'indah':   'pemandangan yang indah',
    'bersih':  'kebersihan lokasi',
    'nyaman':  'kenyamanan berlibur',
    'murah':   'harga yang terjangkau',
    'lengkap': 'kelengkapan fasilitas',
    'ramah':   'keramahan warga/petugas',
    'sejuk':   'suasana yang sejuk',
    'ombak':   'kondisi ombak yang tenang',
}
# Kata umum yang gak informatif, dilewati saat cari isu/pujian utama
STOPWORDS_RINGKASAN = {'pantai','tidak','sangat','waktu','ada','yang','dan','ini','itu','kunjung','dgn','utk'}

# Rekomendasi tindakan konkret per isu (dipakai di Kartu Pantai & PDF, bukan cuma nama masalah)
REKOMENDASI_AKSI = {
    'jalan':   'Perbaikan akses jalan menuju lokasi',
    'rusak':   'Perbaikan infrastruktur/fasilitas yang rusak',
    'sampah':  'Peningkatan pengelolaan sampah & kebersihan area',
    'parkir':  'Penataan & perluasan area parkir',
    'tiket':   'Evaluasi kembali harga tiket masuk',
    'akses':   'Perbaikan akses menuju lokasi',
    'antre':   'Penambahan petugas/loket untuk mengurangi antrean',
    'antri':   'Penambahan petugas/loket untuk mengurangi antrean',
    'toilet':  'Penambahan/perbaikan fasilitas toilet',
    'mahal':   'Evaluasi kembali harga yang dikenakan ke pengunjung',
    'macet':   'Pengaturan lalu lintas untuk mengurangi kemacetan',
    'ombak':   'Pemasangan rambu keselamatan terkait kondisi ombak',
    'ramai':   'Manajemen kepadatan pengunjung, terutama saat musim liburan',
    'horeg':   'Penertiban penggunaan sound system berlebihan',
    'berisik': 'Penertiban sumber kebisingan di area wisata',
}


def _generate_ringkasan(stats, pantai_filter=None):
    total = stats['total_data']
    if total == 0:
        return None

    pct_pos = stats['pct_positif']
    pct_neg = stats['pct_negatif']

    # Verdict keseluruhan
    if pct_pos >= 70:
        verdict, warna = 'Sangat Baik', 'green'
    elif pct_pos >= 50:
        verdict, warna = 'Cukup Baik', 'blue'
    elif pct_neg >= 30:
        verdict, warna = 'Perlu Perhatian', 'red'
    else:
        verdict, warna = 'Cenderung Netral', 'yellow'

    # Ambil 2-3 kata pujian & isu paling relevan (skip stopwords)
    def top_relevan(top_list, kamus, maks=3):
        hasil = []
        for kata, _ in top_list:
            kata = kata.lower()
            if kata in STOPWORDS_RINGKASAN:
                continue
            if kata in kamus:
                hasil.append(kamus[kata])
            if len(hasil) >= maks:
                break
        return hasil

    pujian = top_relevan(stats['top_positif'], KATA_PUJIAN)
    isu    = top_relevan(stats['top_negatif'], KATA_ISU)

    lokasi = f"di {pantai_filter}" if pantai_filter else f"di {stats['total_datasets']} lokasi pantai"

    narasi = (
        f"Dari {total:,} ulasan wisatawan {lokasi}, "
        f"{pct_pos}% menunjukkan kesan positif, {pct_neg}% negatif, "
        f"dan {stats['pct_netral']}% bersifat netral."
    )
    if pujian:
        narasi += f" Wisatawan paling banyak memuji {', '.join(pujian)}."
    if isu:
        narasi += f" Keluhan yang paling sering muncul terkait {', '.join(isu)}."

    return {
        'verdict': verdict,
        'warna'  : warna,
        'narasi' : narasi,
        'pujian' : pujian,
        'isu'    : isu,
    }


def _generate_kartu_pantai(user_id):
    """Buat ringkasan status + rekomendasi otomatis untuk tiap pantai."""
    pantai_list = db.session.query(DataItem.nama_pantai)\
        .join(Dataset)\
        .filter(Dataset.user_id == user_id,
                DataItem.nama_pantai != None,
                DataItem.nama_pantai != '')\
        .distinct().order_by(DataItem.nama_pantai).all()
    pantai_list = [p.nama_pantai for p in pantai_list]

    kartu = []
    for nama in pantai_list:
        q = DataItem.query.join(Dataset)\
            .filter(Dataset.user_id == user_id, DataItem.nama_pantai == nama)

        total = q.count()
        if total == 0:
            continue

        pos = q.filter(DataItem.label == 'positif').count()
        neg = q.filter(DataItem.label == 'negatif').count()
        net = q.filter(DataItem.label == 'netral').count()

        pct_pos = round(pos / total * 100, 1)
        pct_neg = round(neg / total * 100, 1)
        pct_net = round(net / total * 100, 1)

        # Status badge
        if pct_neg >= 20:
            status, warna, icon = 'Perlu Perhatian', 'red', '🔴'
        elif pct_neg >= 10:
            status, warna, icon = 'Cukup', 'yellow', '🟡'
        else:
            status, warna, icon = 'Baik', 'green', '🟢'

        # Kata dominan negatif utk pantai ini → rekomendasi tindakan (bukan cuma nama isu)
        items = q.filter(DataItem.label == 'negatif',
                          DataItem.is_preprocessed == True,
                          DataItem.teks_preprocessed != None).all()
        words = []
        for item in items:
            words.extend(item.teks_preprocessed.split())
        top_neg_words = Counter(words).most_common(10)

        rekomendasi = []
        for kata, _ in top_neg_words:
            kata = kata.lower()
            if kata in STOPWORDS_RINGKASAN:
                continue
            if kata in REKOMENDASI_AKSI and REKOMENDASI_AKSI[kata] not in rekomendasi:
                rekomendasi.append(REKOMENDASI_AKSI[kata])
            if len(rekomendasi) >= 2:
                break

        if not rekomendasi:
            rekomendasi = ['Tidak ada isu signifikan yang perlu ditindaklanjuti']

        kartu.append({
            'nama'       : nama,
            'total'      : total,
            'pct_pos'    : pct_pos,
            'pct_neg'    : pct_neg,
            'pct_net'    : pct_net,
            'status'     : status,
            'warna'      : warna,
            'icon'       : icon,
            'rekomendasi': rekomendasi,
        })

    # Urutkan: yang paling "Perlu Perhatian" (pct_neg tertinggi) di atas
    kartu.sort(key=lambda k: k['pct_neg'], reverse=True)
    return kartu


# ─────────────────────────────────────────────────────────────────────────
#  Route: Unduh Ringkasan PDF
# ─────────────────────────────────────────────────────────────────────────
@hasil_riset_bp.route('/hasil-riset/download-pdf')
@login_required
def download_pdf():
    filter_pantai = request.args.get('pantai', '')

    def base_q():
        q = DataItem.query.join(Dataset).filter(Dataset.user_id == current_user.id)
        if filter_pantai:
            q = q.filter(DataItem.nama_pantai == filter_pantai)
        return q

    total_data = base_q().count()
    if total_data == 0:
        flash('Tidak ada data untuk diunduh.', 'danger')
        return redirect(url_for('hasil_riset.index'))

    label_q = db.session.query(DataItem.label, func.count(DataItem.id))\
        .join(Dataset).filter(Dataset.user_id == current_user.id)
    if filter_pantai:
        label_q = label_q.filter(DataItem.nama_pantai == filter_pantai)
    counts = {(r[0] or 'unknown'): r[1] for r in label_q.group_by(DataItem.label).all()}
    positif, negatif, netral = counts.get('positif', 0), counts.get('negatif', 0), counts.get('netral', 0)
    pct_positif = round(positif / total_data * 100, 1)
    pct_negatif = round(negatif / total_data * 100, 1)
    pct_netral  = round(netral  / total_data * 100, 1)

    def get_top_words(label, n=10):
        q = DataItem.query.join(Dataset).filter(
            Dataset.user_id == current_user.id, DataItem.label == label,
            DataItem.is_preprocessed == True, DataItem.teks_preprocessed != None)
        if filter_pantai:
            q = q.filter(DataItem.nama_pantai == filter_pantai)
        words = []
        for item in q.all():
            words.extend(item.teks_preprocessed.split())
        return Counter(words).most_common(n)

    mini_stats = {
        'total_data': total_data, 'pct_positif': pct_positif,
        'pct_negatif': pct_negatif, 'pct_netral': pct_netral,
        'total_datasets': Dataset.query.filter_by(user_id=current_user.id).count(),
        'top_positif': get_top_words('positif'), 'top_negatif': get_top_words('negatif'),
    }
    ringkasan = _generate_ringkasan(mini_stats, filter_pantai)
    kartu_pantai = _generate_kartu_pantai(current_user.id)
    if filter_pantai:
        kartu_pantai = [k for k in kartu_pantai if k['nama'] == filter_pantai]

    # ── Build PDF ──
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=2*cm, bottomMargin=2*cm,
                             leftMargin=2*cm, rightMargin=2*cm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('T', parent=styles['Title'], fontSize=18, spaceAfter=6)
    sub_style   = ParagraphStyle('S', parent=styles['Normal'], textColor=colors.grey, spaceAfter=4)
    head_style  = ParagraphStyle('H', parent=styles['Heading2'], spaceBefore=16, spaceAfter=8)
    body_style  = styles['Normal']

    story = [
        Paragraph("Ringkasan Hasil Riset Analisis Sentimen", title_style),
        Paragraph(f"Wisata Pantai {filter_pantai}" if filter_pantai else "Seluruh Lokasi Pantai", sub_style),
        Paragraph(f"Diunduh: {datetime.now().strftime('%d %B %Y, %H:%M')}", sub_style),
    ]

    story.append(Paragraph("Ringkasan Angka", head_style))
    t = Table([
        ['Total Ulasan', f"{total_data:,}"],
        ['Positif', f"{positif:,} ({pct_positif}%)"],
        ['Negatif', f"{negatif:,} ({pct_negatif}%)"],
        ['Netral',  f"{netral:,} ({pct_netral}%)"],
    ], colWidths=[6*cm, 6*cm])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (0,-1), colors.HexColor('#F3F4F6')),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#E5E7EB')),
        ('FONTSIZE', (0,0), (-1,-1), 10),
        ('TOPPADDING', (0,0), (-1,-1), 6), ('BOTTOMPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t)

    if ringkasan:
        story.append(Paragraph("Ringkasan Eksekutif", head_style))
        story.append(Paragraph(f"<b>Status: {ringkasan['verdict']}</b>", body_style))
        story.append(Spacer(1, 6))
        story.append(Paragraph(ringkasan['narasi'], body_style))

    if not filter_pantai and kartu_pantai:
        story.append(Paragraph("Rekomendasi per Pantai", head_style))
        story.append(Paragraph(
            "Kolom \"Rekomendasi Tindak Lanjut\" berisi saran perbaikan berdasarkan keluhan "
            "yang paling sering muncul pada ulasan bersentimen negatif di lokasi tersebut.",
            ParagraphStyle('note', parent=body_style, fontSize=8, textColor=colors.grey, spaceAfter=8)
        ))
        rows = [['Pantai', 'Total', '% Pos', '% Net', '% Neg', 'Status', 'Rekomendasi Tindak Lanjut']]
        for k in kartu_pantai:
            rekom_text = '<br/>'.join(f"• {r}" for r in k['rekomendasi'])
            rows.append([k['nama'], str(k['total']), f"{k['pct_pos']}%", f"{k['pct_net']}%", f"{k['pct_neg']}%",
                         k['status'], Paragraph(rekom_text, body_style)])
        tbl = Table(rows, colWidths=[2.8*cm,1.2*cm,1.4*cm,1.4*cm,1.4*cm,2*cm,5.8*cm], repeatRows=1)
        tbl.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#2563EB')),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#E5E7EB')),
            ('VALIGN', (0,0), (-1,-1), 'TOP'),
            ('TOPPADDING', (0,0), (-1,-1), 5), ('BOTTOMPADDING', (0,0), (-1,-1), 5),
        ]))
        story.append(tbl)

    doc.build(story)
    buffer.seek(0)
    filename = f"ringkasan_{(filter_pantai or 'semua_pantai').replace(' ', '_')}.pdf"
    return send_file(buffer, mimetype='application/pdf', as_attachment=True, download_name=filename)


@hasil_riset_bp.route('/hasil-riset')
@login_required
def index():
    # ── Filter pantai ─────────────────────────────────────────────────────────
    filter_pantai = request.args.get('pantai', '')

    # ── Ambil semua nama pantai untuk dropdown ────────────────────────────────
    pantai_list = db.session.query(DataItem.nama_pantai)\
        .join(Dataset)\
        .filter(Dataset.user_id == current_user.id,
                DataItem.nama_pantai != None,
                DataItem.nama_pantai != '')\
        .distinct()\
        .order_by(DataItem.nama_pantai)\
        .all()
    pantai_list = [p.nama_pantai for p in pantai_list]

    # ── Base query dengan filter pantai ──────────────────────────────────────
    def base_q():
        q = DataItem.query.join(Dataset)\
            .filter(Dataset.user_id == current_user.id)
        if filter_pantai:
            q = q.filter(DataItem.nama_pantai == filter_pantai)
        return q

    # ── Total & label ─────────────────────────────────────────────────────────
    total_data = base_q().count()

    label_q = db.session.query(
        DataItem.label, func.count(DataItem.id)
    ).join(Dataset).filter(Dataset.user_id == current_user.id)
    if filter_pantai:
        label_q = label_q.filter(DataItem.nama_pantai == filter_pantai)
    label_rows = label_q.group_by(DataItem.label).all()

    db_counts   = {(r[0] or 'unknown'): r[1] for r in label_rows}
    positif     = db_counts.get('positif', 0)
    negatif     = db_counts.get('negatif', 0)
    netral      = db_counts.get('netral',  0)
    pct_positif = round(positif / total_data * 100, 1) if total_data > 0 else 0
    pct_negatif = round(negatif / total_data * 100, 1) if total_data > 0 else 0
    pct_netral  = round(netral  / total_data * 100, 1) if total_data > 0 else 0

    # ── Preprocessing stats ───────────────────────────────────────────────────
    total_preprocessed = base_q()\
        .filter(DataItem.is_preprocessed == True).count()
    belum_preprocessed = total_data - total_preprocessed

    prep_items = base_q()\
        .filter(DataItem.is_preprocessed == True,
                DataItem.teks_preprocessed != None)\
        .with_entities(DataItem.teks_preprocessed, DataItem.teks).all()

    panjang_prep = [len(i.teks_preprocessed.split()) for i in prep_items if i.teks_preprocessed]
    panjang_asli = [len(i.teks.split()) for i in prep_items if i.teks]
    rata_prep    = round(sum(panjang_prep) / len(panjang_prep), 1) if panjang_prep else 0
    rata_asli    = round(sum(panjang_asli) / len(panjang_asli), 1) if panjang_asli else 0
    maks_prep    = max(panjang_prep) if panjang_prep else 0
    min_prep     = min(panjang_prep) if panjang_prep else 0

    item_terpanjang = max(prep_items, key=lambda x: len(x.teks_preprocessed.split()) if x.teks_preprocessed else 0) if prep_items else None
    item_terpendek  = min(prep_items, key=lambda x: len(x.teks_preprocessed.split()) if x.teks_preprocessed else 999) if prep_items else None

    all_words = []
    for item in prep_items:
        if item.teks_preprocessed:
            all_words.extend(item.teks_preprocessed.split())
    top_kata = Counter(all_words).most_common(10)

    # ── Top kata per sentimen ─────────────────────────────────────────────────
    def get_top_words_by_label(label, n=10):
        q = DataItem.query.join(Dataset)\
            .filter(Dataset.user_id == current_user.id,
                    DataItem.label == label,
                    DataItem.is_preprocessed == True,
                    DataItem.teks_preprocessed != None)
        if filter_pantai:
            q = q.filter(DataItem.nama_pantai == filter_pantai)
        items = q.all()
        words = []
        for item in items:
            words.extend(item.teks_preprocessed.split())
        return Counter(words).most_common(n)

    top_positif = get_top_words_by_label('positif')
    top_negatif = get_top_words_by_label('negatif')
    top_netral  = get_top_words_by_label('netral')

    # ── Dataset info ──────────────────────────────────────────────────────────
    datasets       = Dataset.query.filter_by(user_id=current_user.id)\
                            .order_by(Dataset.created_at.desc()).all()
    total_datasets = len(datasets)

    # ── Tabel sample ──────────────────────────────────────────────────────────
    sample_items = base_q()\
        .filter(DataItem.is_preprocessed == True).all()
    tabel = [{
        'teks'             : item.teks[:120],
        'teks_preprocessed': (item.teks_preprocessed or '')[:120],
        'label'            : item.label,
        'dataset'          : item.dataset.nama,
        'nama_pantai'      : item.nama_pantai or '-',
    } for item in sample_items]

    # ── Chart per dataset ─────────────────────────────────────────────────────
    chart_q = db.session.query(
        Dataset.nama,
        func.sum(func.IF(DataItem.label == 'positif', 1, 0)).label('positif'),
        func.sum(func.IF(DataItem.label == 'negatif', 1, 0)).label('negatif'),
        func.sum(func.IF(DataItem.label == 'netral',  1, 0)).label('netral'),
    ).join(DataItem).filter(Dataset.user_id == current_user.id)
    if filter_pantai:
        chart_q = chart_q.filter(DataItem.nama_pantai == filter_pantai)
    dataset_chart = chart_q.group_by(Dataset.id, Dataset.nama)\
        .order_by(Dataset.created_at.asc()).all()

    # ── Evaluasi model ────────────────────────────────────────────────────────
    report_path = os.path.join(current_app.root_path, 'hasil_svm', 'classification_report.txt')
    report_text = ''
    if os.path.exists(report_path):
        with open(report_path, 'r', encoding='utf-8') as f:
            report_text = f.read()
    metrics = _parse_metrics(report_text)

    # ── Riwayat hasil klasifikasi SVM ─────────────────────────────────────────
    riwayat_klasifikasi = HasilKlasifikasi.query\
        .filter_by(user_id=current_user.id)\
        .order_by(HasilKlasifikasi.created_at.desc()).all()
    last_klasifikasi = riwayat_klasifikasi[0] if riwayat_klasifikasi else None

    stats = {
        # Filter
        'pantai_list'       : pantai_list,
        'filter_pantai'     : filter_pantai,
        # Label
        'total_data'        : total_data,
        'positif'           : positif,
        'negatif'           : negatif,
        'netral'            : netral,
        'pct_positif'       : pct_positif,
        'pct_negatif'       : pct_negatif,
        'pct_netral'        : pct_netral,
        # Preprocessing
        'total_preprocessed': total_preprocessed,
        'belum_preprocessed': belum_preprocessed,
        'rata_prep'         : rata_prep,
        'rata_asli'         : rata_asli,
        'maks_prep'         : maks_prep,
        'min_prep'          : min_prep,
        'teks_terpanjang'   : item_terpanjang.teks[:300] if item_terpanjang else '-',
        'teks_terpendek'    : item_terpendek.teks[:300]  if item_terpendek  else '-',
        'top_kata'          : top_kata,
        # Top kata per sentimen
        'top_positif'       : top_positif,
        'top_negatif'       : top_negatif,
        'top_netral'        : top_netral,
        'chart_pos_labels'  : json.dumps([k[0] for k in top_positif]),
        'chart_pos_values'  : json.dumps([k[1] for k in top_positif]),
        'chart_neg_labels'  : json.dumps([k[0] for k in top_negatif]),
        'chart_neg_values'  : json.dumps([k[1] for k in top_negatif]),
        'chart_neu_labels'  : json.dumps([k[0] for k in top_netral]),
        'chart_neu_values'  : json.dumps([k[1] for k in top_netral]),
        # Dataset
        'total_datasets'    : total_datasets,
        'datasets'          : datasets,
        'tabel'             : tabel,
        # Evaluasi
        'akurasi'           : metrics['akurasi'],
        'precision_pos'     : metrics['precision_pos'],
        'recall_pos'        : metrics['recall_pos'],
        'f1_pos'            : metrics['f1_pos'],
        'support_pos'       : metrics['support_pos'],
        'precision_neg'     : metrics['precision_neg'],
        'recall_neg'        : metrics['recall_neg'],
        'f1_neg'            : metrics['f1_neg'],
        'support_neg'       : metrics['support_neg'],
        'precision_neu'     : metrics['precision_neu'],
        'recall_neu'        : metrics['recall_neu'],
        'f1_neu'            : metrics['f1_neu'],
        'support_neu'       : metrics['support_neu'],
        'macro_f1'          : metrics['macro_f1'],
        'weighted_f1'       : metrics['weighted_f1'],
        'has_report'        : bool(report_text),
        # Hasil Klasifikasi SVM
        'riwayat_klasifikasi': riwayat_klasifikasi,
        'last_klasifikasi'   : last_klasifikasi,
        'total_diklasifikasi': sum(r.total_data for r in riwayat_klasifikasi),
        'chart_svm_labels'   : json.dumps(['Positif', 'Negatif', 'Netral']),
        'chart_svm_values'   : json.dumps([
            sum(r.pred_positif for r in riwayat_klasifikasi),
            sum(r.pred_negatif for r in riwayat_klasifikasi),
            sum(r.pred_netral  for r in riwayat_klasifikasi),
        ]),
        # Charts
        'chart_pie_labels'  : json.dumps(['Positif','Negatif','Netral']),
        'chart_pie_values'  : json.dumps([positif, negatif, netral]),
        'chart_ds_labels'   : json.dumps([d.nama[:15] for d in dataset_chart]),
        'chart_ds_positif'  : json.dumps([int(d.positif or 0) for d in dataset_chart]),
        'chart_ds_negatif'  : json.dumps([int(d.negatif or 0) for d in dataset_chart]),
        'chart_ds_netral'   : json.dumps([int(d.netral  or 0) for d in dataset_chart]),
        'chart_kata_labels' : json.dumps([k[0] for k in top_kata]),
        'chart_kata_values' : json.dumps([k[1] for k in top_kata]),
    }
    ringkasan = _generate_ringkasan(stats, filter_pantai)
    stats['ringkasan'] = ringkasan
    stats['kartu_pantai'] = _generate_kartu_pantai(current_user.id)
    return render_template('hasil_riset.html', stats=stats)