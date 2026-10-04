import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.lines import Line2D
import numpy as np

MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Ags', 'Sep', 'Okt', 'Nov', 'Des']

PARETO_COLORS = {
    'A': '#EF4444',  # Red
    'B': '#F59E0B',  # Amber
    'C': '#94A3B8'   # Slate / Gray
}

def get_pareto_clean_class(pareto_class):
    """Normalizes any pareto class string into 'A', 'B', or 'C'."""
    if not pareto_class:
        return 'C'
    cls_clean = str(pareto_class).upper().replace('KELAS', '').strip()
    if 'A' in cls_clean:
        return 'A'
    elif 'B' in cls_clean:
        return 'B'
    elif 'C' in cls_clean:
        return 'C'
    return 'C'

def get_pareto_color(pareto_class):
    """Returns official visual hex color for a given Pareto class."""
    cls_clean = get_pareto_clean_class(pareto_class)
    return PARETO_COLORS.get(cls_clean, '#94A3B8')

def format_rupiah(x, pos=None):
    """Formats numbers to friendly Indonesian currency abbreviations."""
    if x is None:
        return '0'
    try:
        x = float(x)
    except (ValueError, TypeError):
        return '0'
    if np.isnan(x) or np.isinf(x):
        return '0'

    abs_x = abs(x)
    if abs_x < 0.5:
        return '0'
    if abs_x >= 1_000_000_000:
        val = x * 1e-9
        s = f'{val:.1f}'.replace('.', ',') if abs(val - round(val)) >= 0.05 else f'{round(val):.0f}'
        return f'{s} M'
    elif abs_x >= 1_000_000:
        val = x * 1e-6
        s = f'{val:.1f}'.replace('.', ',') if abs(val - round(val)) >= 0.05 else f'{round(val):.0f}'
        return f'{s} Jt'
    elif abs_x >= 1_000:
        val = x * 1e-3
        s = f'{val:.1f}'.replace('.', ',') if abs(val - round(val)) >= 0.05 else f'{round(val):.0f}'
        return f'{s} Rb'
    else:
        return f'{x:.0f}'

def render_12_month_trend(fig, yearly_trend, item_name, year=2026, metric_mode='DUAL', is_dark_mode=True, show_badges=True):
    """
    Renders 12-month sales trend from January to December with continuous line
    and month-specific Pareto class color markers and annotations.
    """
    fig.clear()
    
    # Modern clean palette (Slate theme)
    bg_color = '#0F172A' if is_dark_mode else '#F8FAFC'
    card_bg = '#1E293B' if is_dark_mode else '#FFFFFF'
    text_color = '#F1F5F9' if is_dark_mode else '#0F172A'
    muted_text = '#94A3B8' if is_dark_mode else '#64748B'
    grid_color = '#334155' if is_dark_mode else '#E2E8F0'
    line_sales = '#38BDF8'   # Sky Blue
    line_qty = '#34D399'     # Emerald Green
    
    fig.patch.set_facecolor(bg_color)
    
    if not yearly_trend or not item_name:
        ax = fig.add_subplot(111)
        ax.set_facecolor(card_bg)
        ax.text(0.5, 0.5, "Pilih barang dari daftar untuk melihat grafik tren 12 bulan (Januari - Desember)",
                horizontalalignment='center', verticalalignment='center',
                transform=ax.transAxes, color=muted_text, fontsize=12, fontweight='bold')
        ax.set_xticks([])
        ax.set_yticks([])
        return fig
        
    x = np.arange(12)  # 0 to 11 for Jan to Dec
    
    active_indices = [i for i, m in enumerate(yearly_trend) if m.get('has_data')]
    active_count = len(active_indices)
    
    if active_count == 0:
        ax = fig.add_subplot(111)
        ax.set_facecolor(card_bg)
        ax.set_xlim(-0.6, 11.6)
        ax.set_xticks(x)
        ax.set_xticklabels(MONTH_LABELS, color=muted_text, fontsize=9.5, fontweight='bold')
        ax.tick_params(axis='x', colors=muted_text, pad=6)
        for spine in ax.spines.values():
            spine.set_color(grid_color)
            spine.set_linewidth(1.0)
        ax.set_yticks([])
        ax.grid(True, linestyle=':', alpha=0.15, color=grid_color)
        ax.text(0.5, 0.5, f"Belum ada data transaksi untuk barang ini di tahun {year}",
                horizontalalignment='center', verticalalignment='center',
                transform=ax.transAxes, color=muted_text, fontsize=11, fontweight='bold')
        ax.set_title(f"{item_name}  —  Tren Bulanan {year}  [Belum Ada Data]",
                     color=text_color, fontsize=11.5, fontweight='bold', pad=12)
        fig.tight_layout()
        return fig

    def _to_float(v):
        if v is None:
            return 0.0
        try:
            f = float(v)
            return 0.0 if np.isnan(f) or np.isinf(f) else f
        except (ValueError, TypeError):
            return 0.0

    # Extract values
    sales_plot = [_to_float(m.get('sales_amount')) if m.get('has_data') else None for m in yearly_trend]
    qty_plot = [_to_float(m.get('qty_sold')) if m.get('has_data') else None for m in yearly_trend]
    
    ax1 = fig.add_subplot(111)
    ax1.set_facecolor(card_bg)
    
    # Draw faint vertical guidelines for all 12 months
    for i in range(12):
        if i in active_indices:
            ax1.axvline(x=i, color=grid_color, linestyle='-', alpha=0.35, linewidth=1.2)
        else:
            ax1.axvline(x=i, color=grid_color, linestyle=':', alpha=0.15, linewidth=1)
            
    lines = []
    labels = []
    
    # Marker colors per active point based on monthly Pareto class
    marker_colors = [get_pareto_color(yearly_trend[i].get('pareto_class')) for i in active_indices]
    ax2 = None
    
    max_sales = max([sales_plot[i] for i in active_indices]) if active_indices else 0.0
    max_qty = max([qty_plot[i] for i in active_indices]) if active_indices else 0.0

    # 1. Mode QTY ONLY
    if metric_mode == 'QTY':
        # Continuous line connecting all active points
        if active_count > 1:
            line1 = ax1.plot(active_indices, [qty_plot[i] for i in active_indices], 
                             color=line_qty, linewidth=2.8, label='Kuantitas Terjual (Pcs)', zorder=4)
            lines.extend(line1)
            labels.append('Kuantitas Terjual (Pcs)')
            
        # Scatter for active points with Pareto class colors & glow effect
        if active_count > 0:
            ax1.scatter(active_indices, [qty_plot[i] for i in active_indices], 
                        c=marker_colors, s=150, alpha=0.25, zorder=4)
            ax1.scatter(active_indices, [qty_plot[i] for i in active_indices], 
                        c=marker_colors, s=80, zorder=5, edgecolors='#FFFFFF', linewidth=1.5)
            
        ax1.set_ylabel('Kuantitas Terjual (Pcs)', color=line_qty, fontsize=11, fontweight='bold')
        ax1.tick_params(axis='y', labelcolor=line_qty, labelsize=9)
        ax1.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax1.set_ylim(bottom=0, top=max(max_qty * 1.25, 5.0))
        
        # Annotations (optional, omitted by default for clean presentation)
        if show_badges:
            for idx in active_indices:
                val = qty_plot[idx]
                cls_letter = get_pareto_clean_class(yearly_trend[idx].get('pareto_class'))
                pt_col = get_pareto_color(cls_letter)
                formatted_qty = f"{val:,.0f}".replace(",", ".")
                ax1.annotate(f"[{cls_letter}] {formatted_qty} Pcs", (idx, val), textcoords="offset points", 
                             xytext=(0, 10), ha='center', fontsize=9, color=line_qty, fontweight='bold',
                             bbox=dict(boxstyle="round,pad=0.25", fc=card_bg, ec=pt_col, lw=1.5, alpha=0.95))

    # 2. Mode SALES ONLY
    elif metric_mode == 'SALES':
        # Continuous line connecting all active points
        if active_count > 1:
            line1 = ax1.plot(active_indices, [sales_plot[i] for i in active_indices], 
                             color=line_sales, linewidth=2.8, label='Nilai Penjualan (Rp)', zorder=4)
            lines.extend(line1)
            labels.append('Nilai Penjualan (Rp)')
            
        # Scatter for active points with Pareto class colors & glow effect
        if active_count > 0:
            ax1.scatter(active_indices, [sales_plot[i] for i in active_indices], 
                        c=marker_colors, s=150, alpha=0.25, zorder=4)
            ax1.scatter(active_indices, [sales_plot[i] for i in active_indices], 
                        c=marker_colors, s=80, zorder=5, edgecolors='#FFFFFF', linewidth=1.5)
            
        ax1.set_ylabel('Nilai Penjualan (Rp)', color=line_sales, fontsize=11, fontweight='bold')
        ax1.yaxis.set_major_formatter(FuncFormatter(format_rupiah))
        ax1.tick_params(axis='y', labelcolor=line_sales, labelsize=9)
        ax1.set_ylim(bottom=0, top=max(max_sales * 1.25, 10000.0))
        
        # Annotations (optional, omitted by default for clean presentation)
        if show_badges:
            for idx in active_indices:
                val = sales_plot[idx]
                cls_letter = get_pareto_clean_class(yearly_trend[idx].get('pareto_class'))
                pt_col = get_pareto_color(cls_letter)
                ax1.annotate(f"[{cls_letter}] Rp {format_rupiah(val)}", (idx, val), textcoords="offset points", 
                             xytext=(0, 10), ha='center', fontsize=9, color=line_sales, fontweight='bold',
                             bbox=dict(boxstyle="round,pad=0.25", fc=card_bg, ec=pt_col, lw=1.5, alpha=0.95))

    # 3. Mode DUAL AXIS (Default)
    else:
        # Sales continuous line (left axis)
        if active_count > 1:
            line1 = ax1.plot(active_indices, [sales_plot[i] for i in active_indices], 
                             color=line_sales, linewidth=2.5, label='Penjualan (Rp)', zorder=4)
            lines.extend(line1)
            labels.append('Penjualan (Rp)')
            
        # Sales points with Pareto colors & glow effect
        if active_count > 0:
            ax1.scatter(active_indices, [sales_plot[i] for i in active_indices], 
                        c=marker_colors, s=140, alpha=0.25, zorder=4)
            ax1.scatter(active_indices, [sales_plot[i] for i in active_indices], 
                        c=marker_colors, s=70, zorder=5, edgecolors='#FFFFFF', linewidth=1.5)
            
        ax1.set_ylabel('Penjualan (Rp)', color=line_sales, fontsize=10, fontweight='bold')
        ax1.yaxis.set_major_formatter(FuncFormatter(format_rupiah))
        ax1.tick_params(axis='y', labelcolor=line_sales, labelsize=9)
        ax1.set_ylim(bottom=0, top=max(max_sales * 1.32, 10000.0))
        
        # Right Axis for Qty
        ax2 = ax1.twinx()
        if active_count > 1:
            line2 = ax2.plot(active_indices, [qty_plot[i] for i in active_indices], 
                             color=line_qty, linewidth=2.2, linestyle='--', label='Qty (Pcs)', zorder=4)
            lines.extend(line2)
            labels.append('Qty (Pcs)')
            
        if active_count > 0:
            ax2.scatter(active_indices, [qty_plot[i] for i in active_indices], 
                        c=marker_colors, marker='^', s=130, alpha=0.25, zorder=4)
            ax2.scatter(active_indices, [qty_plot[i] for i in active_indices], 
                        c=marker_colors, marker='^', s=65, zorder=5, edgecolors='#FFFFFF', linewidth=1.4)
            
        ax2.set_ylabel('Qty (Pcs)', color=line_qty, fontsize=10, fontweight='bold')
        ax2.tick_params(axis='y', labelcolor=line_qty, labelsize=9)
        ax2.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax2.set_ylim(bottom=0, top=max(max_qty * 1.32, 5.0))
        
        # Annotations for both axes (optional, omitted by default for clean presentation)
        if show_badges:
            for idx in active_indices:
                s_val = sales_plot[idx]
                q_val = qty_plot[idx]
                cls_letter = get_pareto_clean_class(yearly_trend[idx].get('pareto_class'))
                pt_col = get_pareto_color(cls_letter)
                formatted_q = f"{q_val:,.0f}".replace(",", ".")
                ax1.annotate(f"[{cls_letter}] Rp {format_rupiah(s_val)}", (idx, s_val), textcoords="offset points", 
                             xytext=(0, 13), ha='center', fontsize=8.5, color=line_sales, fontweight='bold',
                             bbox=dict(boxstyle="round,pad=0.22", fc=card_bg, ec=pt_col, lw=1.4, alpha=0.95))
                q_xytext = (0, 26) if q_val <= 0 else (0, -21)
                ax2.annotate(f"{formatted_q} Pcs", (idx, q_val), textcoords="offset points", 
                             xytext=q_xytext, ha='center', fontsize=8.5, color=line_qty, fontweight='bold',
                             bbox=dict(boxstyle="round,pad=0.22", fc=card_bg, ec=pt_col, lw=1.2, alpha=0.95))

    # X-Axis Styling
    ax1.set_xlim(-0.6, 11.6)
    ax1.set_xticks(x)
    ax1.set_xticklabels(MONTH_LABELS, color=text_color, fontsize=9.5, fontweight='bold')
    ax1.tick_params(axis='x', colors=text_color, pad=6)
    
    # Highlight month labels on the X-axis for active months
    for idx, tick_label in enumerate(ax1.get_xticklabels()):
        if idx in active_indices:
            tick_label.set_color('#38BDF8')
            tick_label.set_fontweight('bold')
            tick_label.set_fontsize(10.5)
        else:
            tick_label.set_color(muted_text)
            
    ax1.grid(True, linestyle='--', alpha=0.2, color=grid_color)
    
    # Configure spines color for clean dark/light mode borders
    for spine in ax1.spines.values():
        spine.set_color(grid_color)
        spine.set_linewidth(1.0)
    if ax2 is not None:
        for spine in ax2.spines.values():
            spine.set_color(grid_color)
            spine.set_linewidth(1.0)
    
    # Legend: Line labels + Pareto Class markers (rendered on topmost axis)
    legend_handles = list(lines)
    legend_labels = list(labels)
    if active_count > 0:
        classes_present = sorted(list(set(
            get_pareto_clean_class(yearly_trend[i].get('pareto_class')) for i in active_indices
        )))
        for c in ['A', 'B', 'C']:
            if c in classes_present:
                legend_handles.append(
                    Line2D([0], [0], marker='o', color='w', label=f'Titik Kelas {c}',
                           markerfacecolor=PARETO_COLORS[c], markeredgecolor='#FFFFFF', markersize=7)
                )
                legend_labels.append(f'Titik Kelas {c}')
                
    top_ax = ax2 if ax2 is not None else ax1
    if legend_handles:
        top_ax.legend(legend_handles, legend_labels, loc='upper left', frameon=True, 
                      facecolor=bg_color, edgecolor=grid_color, labelcolor=text_color, fontsize=8.5)
    
    # Simplified Clean Title (f"{item_name}  —  Tren Bulanan {year}")
    if active_count == 1:
        # Friendly watermark hint for single month
        ax1.text(0.5, 0.12, "Tips: Unggah laporan bulan lain untuk mengaktifkan garis tren pergerakan penjualan",
                 horizontalalignment='center', verticalalignment='center',
                 transform=ax1.transAxes, color=muted_text, fontsize=9.5, fontstyle='italic')
        
    ax1.set_title(f"{item_name}  —  Tren Bulanan {year}", 
                  color=text_color, fontsize=12, fontweight='bold', pad=12)
                  
    fig.tight_layout()
    return fig
