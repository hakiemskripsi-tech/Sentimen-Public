from flask import Blueprint, render_template, request
from flask_login import login_required, current_user
from models import db, Dataset, DataItem
from sqlalchemy import func

dashboard_bp = Blueprint('dashboard', __name__)

@dashboard_bp.route('/dashboard')
@login_required
def index():
    # ── Filter nama pantai ────────────────────────────────────
    filter_pantai = request.args.get('pantai', '')

    # ── Ambil semua nama pantai untuk dropdown ────────────────
    pantai_list = db.session.query(DataItem.nama_pantai)\
        .join(Dataset)\
        .filter(Dataset.user_id == current_user.id,
                DataItem.nama_pantai != None,
                DataItem.nama_pantai != '')\
        .distinct()\
        .order_by(DataItem.nama_pantai)\
        .all()
    pantai_list = [p.nama_pantai for p in pantai_list]

    # ── Base query dengan filter pantai ──────────────────────
    base_query = DataItem.query\
        .join(Dataset)\
        .filter(Dataset.user_id == current_user.id)

    if filter_pantai:
        base_query = base_query.filter(DataItem.nama_pantai == filter_pantai)

    # ── Total data ────────────────────────────────────────────
    total_data = base_query.count()

    # ── Hitung per label ──────────────────────────────────────
    label_counts = db.session.query(
        DataItem.label,
        func.count(DataItem.id).label('jumlah')
    ).join(Dataset)\
     .filter(Dataset.user_id == current_user.id)

    if filter_pantai:
        label_counts = label_counts.filter(DataItem.nama_pantai == filter_pantai)

    label_counts = label_counts.group_by(DataItem.label).all()

    counts  = {row.label: row.jumlah for row in label_counts if row.label}
    positif = counts.get('positif', 0)
    negatif = counts.get('negatif', 0)
    netral  = counts.get('netral',  0)

    # ── Persentase ────────────────────────────────────────────
    pct_positif = round(positif / total_data * 100, 1) if total_data > 0 else 0
    pct_negatif = round(negatif / total_data * 100, 1) if total_data > 0 else 0
    pct_netral  = round(netral  / total_data * 100, 1) if total_data > 0 else 0

    # ── Data sudah dipreprocessing ────────────────────────────
    total_preprocessed = base_query\
        .filter(DataItem.is_preprocessed == True)\
        .count()

    # ── Data per dataset (untuk chart bar) ───────────────────
    chart_query = db.session.query(
        Dataset.nama,
        func.sum(func.IF(DataItem.label == 'positif', 1, 0)).label('positif'),
        func.sum(func.IF(DataItem.label == 'negatif', 1, 0)).label('negatif'),
        func.sum(func.IF(DataItem.label == 'netral',  1, 0)).label('netral'),
    ).join(DataItem)\
     .filter(Dataset.user_id == current_user.id)

    if filter_pantai:
        chart_query = chart_query.filter(DataItem.nama_pantai == filter_pantai)

    datasets_chart = chart_query\
        .group_by(Dataset.id, Dataset.nama)\
        .order_by(Dataset.created_at.asc())\
        .all()

    chart_labels  = [d.nama[:20] for d in datasets_chart]
    chart_positif = [int(d.positif or 0) for d in datasets_chart]
    chart_negatif = [int(d.negatif or 0) for d in datasets_chart]
    chart_netral  = [int(d.netral  or 0) for d in datasets_chart]

    stats = {
        'total_data'        : total_data,
        'positif'           : positif,
        'negatif'           : negatif,
        'netral'            : netral,
        'pct_positif'       : pct_positif,
        'pct_negatif'       : pct_negatif,
        'pct_netral'        : pct_netral,
        'total_preprocessed': total_preprocessed,
        'total_datasets'    : len(datasets_chart),
        'chart_labels'      : chart_labels,
        'chart_positif'     : chart_positif,
        'chart_negatif'     : chart_negatif,
        'chart_netral'      : chart_netral,
        # Filter
        'pantai_list'       : pantai_list,
        'filter_pantai'     : filter_pantai,
    }

    return render_template('dashboard.html', stats=stats)