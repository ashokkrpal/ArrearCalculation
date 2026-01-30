import streamlit as st
import pandas as pd
import io
import math
import numpy as np
from collections import defaultdict
from datetime import datetime, timedelta
import warnings
from reportlab.lib.pagesizes import A3
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageTemplate, Frame
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
from reportlab.pdfgen import canvas
from functools import partial
import zipfile

warnings.filterwarnings("ignore", category=FutureWarning)
pd.set_option('future.no_silent_downcasting', True)

def next_month(year, month):
    year = int(float(year)) if pd.notna(year) else 0
    month = int(float(month)) if pd.notna(month) else 0
    dt = datetime(year, month, 1)
    next_dt = dt + timedelta(days=32)
    return next_dt.year, next_dt.month

def safe_int_convert(value):
    try:
        if pd.isna(value):
            return None
        return int(float(value))
    except:
        return None

def create_display_df(df):
    df_display = df.copy().reset_index(drop=True)
    numeric_cols = df_display.select_dtypes(include=[np.number]).columns.tolist()
    df_display[numeric_cols] = df_display[numeric_cols].fillna(0)
    totals = df_display[numeric_cols].sum().round(2)
    total_row = pd.DataFrame([totals], index=['TOTAL'])
    display_df = pd.concat([df_display, total_row], ignore_index=True)
    if 'EMP_NAME' in display_df.columns:
        display_df['EMP_NAME'] = display_df['EMP_NAME'].astype(str)
    return display_df

def display_employee_report(group, emp_code, emp_name):
    display_df = create_display_df(group)
    st.markdown("---")
    col1, col2, col3, col4 = st.columns(4)
    total_gross = float(display_df['GROSS_ARREAR'].iloc[-1])
    total_net = float(display_df['NET_ARREAR'].iloc[-1])
    
    with col1: st.metric("👤 Code", emp_code)
    with col2: st.metric("📛 Name", emp_name)
    with col3: st.metric("💰 Gross", f"₹{total_gross:,.2f}")
    with col4: st.metric("💵 Net", f"₹{total_net:,.2f}")
    
    st.markdown("""
    <style>
    div[data-testid="dataframe"] table tbody tr:last-child td {
        background-color: #ffeb3b !important; 
        font-weight: bold !important; 
        font-size: 14px !important;
    }
    </style>
    """, unsafe_allow_html=True)
    st.dataframe(display_df, width='stretch', height=500)

def create_header_footer(emp_code, emp_name):
    def header_footer(canvas, doc):
        canvas.saveState()
        header_text = f"EMP CODE: {emp_code} | {emp_name}"
        canvas.setFont("Helvetica-Bold", 12)
        canvas.drawString(8*mm, A3[1] - 25*mm, header_text)
        canvas.setFont("Helvetica-Bold", 12)
        page_num = canvas.getPageNumber()
        page_text = f"Page {page_num}"
        canvas.drawRightString(A3[0] - 8*mm, A3[1] - 25*mm, page_text)
        canvas.restoreState()
    return header_footer

def process_sheet1_safe(sheet1_raw):
    valid_rows = []
    invalid_emps = []
    
    for idx, row in sheet1_raw.iterrows():
        try:
            emp_raw = row.get("EMP_CODE")
            year_raw = row.get("YEAR")
            month_raw = row.get("MONTH")
            notional_raw = row.get("NOTIONAL BASIC")
            
            emp = str(emp_raw) if pd.notna(emp_raw) else None
            year = safe_int_convert(year_raw)
            month = safe_int_convert(month_raw)
            notional = float(notional_raw) if pd.notna(notional_raw) else 0.0
            
            if not emp or year is None or month is None or notional <= 0:
                invalid_emps.append(f"Row {idx}: EMP={emp} (Y={year_raw}, M={month_raw}, N={notional_raw})")
                continue
            
            if year <= 0 or month <= 0 or month > 12:
                invalid_emps.append(f"Row {idx}: EMP={emp} (Invalid date: Y={year}, M={month})")
                continue
            
            valid_rows.append({
                "EMP_CODE": emp,
                "YEAR": year,
                "MONTH": month,
                "NOTIONAL BASIC": notional
            })
            
        except Exception as e:
            emp = str(row.get("EMP_CODE", "Unknown"))
            invalid_emps.append(f"Row {idx}: EMP={emp} [{str(e)}]")
    
    if invalid_emps:
        st.warning(f"⚠️ Sheet1: Skipped {len(invalid_emps)} rows\n" + "\n".join(invalid_emps[:5]) + 
                  f"\n... and {len(invalid_emps)-5} more" if len(invalid_emps) > 5 else "")
    
    return pd.DataFrame(valid_rows)

def generate_sheet3_safe(notional_dict, min_date_per_emp):
    sheet3_rows = []
    skipped_emps = []
    
    for emp in notional_dict:
        try:
            min_y = safe_int_convert(min_date_per_emp[emp][0])
            min_m = safe_int_convert(min_date_per_emp[emp][1])
            
            if min_y is None or min_m is None:
                skipped_emps.append(f"EMP {emp}: Invalid min date")
                continue
            
            notional_map = notional_dict[emp]
            first_nb = notional_map.get((min_y, min_m), 0)
            current_y, current_m = min_y, min_m
            prev_revised = None
            
            while current_y < 2020 or (current_y == 2020 and current_m <= 4):
                current_y_int = safe_int_convert(current_y)
                current_m_int = safe_int_convert(current_m)
                
                if current_y_int is None or current_m_int is None:
                    break
                
                key = (current_y_int, current_m_int)
                is_special_2017_1 = (current_y_int == 2017 and current_m_int == 1)
                is_april = (current_m_int == 4)
                
                revised = notional_map.get(key, first_nb) if prev_revised is None else prev_revised
                
                if is_special_2017_1:
                    revised *= 2.5242
                    revised = round(revised)
                if is_april:
                    revised *= 1.03
                    revised = math.ceil(revised / 10) * 10
                if key in notional_map:
                    revised = notional_map[key]
                
                sheet3_rows.append({
                    "EMP_CODE": emp,
                    "YEAR": current_y_int,
                    "MONTH": current_m_int,
                    "REVISED_BASIC_RATE": float(revised)
                })
                prev_revised = revised
                current_y, current_m = next_month(current_y_int, current_m_int)
                
        except Exception as e:
            skipped_emps.append(f"EMP {emp}: {str(e)}")
            continue
    
    if skipped_emps:
        st.warning(f"⚠️ Sheet3: Skipped {len(skipped_emps)} EMPS\n" + "\n".join(skipped_emps[:5]))
    
    return pd.DataFrame(sheet3_rows)

def generate_professional_a3_pdf(group, emp_code, emp_name):
    buffer = io.BytesIO()
    frame = Frame(5*mm, 30*mm, A3[1]-10*mm, A3[0]-50*mm, id='content')
    header_footer_func = create_header_footer(str(emp_code), str(emp_name))
    template = PageTemplate(id='AllPages', frames=[frame], onPage=header_footer_func)
    
    doc = SimpleDocTemplate(
        buffer, 
        pagesize=(A3[1], A3[0]),
        rightMargin=5*mm, leftMargin=5*mm,
        topMargin=40*mm, bottomMargin=25*mm
    )
    doc.addPageTemplates([template])
    
    styles = getSampleStyleSheet()
    header_style = ParagraphStyle(
        'HeaderWrap',
        parent=styles['Normal'],
        fontSize=9,
        alignment=TA_CENTER,
        leading=11,
        spaceBefore=4,
        spaceAfter=4
    )
    
    story = []
    
    left_totals = (
        f"<b>Basic Arrear:</b> Rs.{group['BASIC_ARREAR'].sum():,.0f}<br/>"
        f"<b>DA Arrear:</b> Rs.{group['DA_ARREAR'].sum():,.0f}<br/>"
        f"<b>PERKS Arrear:</b> Rs.{group['PERKS_ARREAR'].sum():,.0f}<br/>"
        f"<b>CFA Arrear:</b> Rs.{group['CFA_ARREAR'].sum():,.0f}<br/>"
        f"<b>HRA Arrear:</b> Rs.{group['HRA_ARREAR'].sum():,.0f}<br/>"
        f"<b>GROSS TOTAL:</b> Rs.{group['GROSS_ARREAR'].sum():,.0f}"
    )
    
    right_totals = (
        f"<b>Encash Arrear:</b> Rs.{group['ENCASH_ARREAR'].sum():,.0f}<br/>"
        f"<b>PF Arrear:</b> Rs.{group['PF_ARREAR'].sum():,.0f}<br/>"
        f"<b>FP Arrear:</b> Rs.{group['FP_ARREAR'].sum():,.0f}<br/>"
        f"<b>7% Pension:</b> Rs.{group['7PCT_ARREAR'].sum():,.0f}<br/>"
        f"<b>2% Pension:</b> Rs.{group['2PCT_ARREAR'].sum():,.0f}<br/>"
        f"<b>NET PAYABLE:</b> Rs.{group['NET_ARREAR'].sum():,.0f}"
    )
    
    story.append(Paragraph("ARREAR REPORT", styles['Title']))
    story.append(Spacer(1, 8))
    story.append(Paragraph(f"EMP CODE: <b>{emp_code}</b> | EMPLOYEE: <b>{emp_name}</b>", styles['Heading2']))
    story.append(Spacer(1, 12))
    
    totals_table = Table([[Paragraph(left_totals, styles['Normal']), Paragraph(right_totals, styles['Normal'])]])
    totals_table.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('ALIGN', (0,0), (0,-1), 'LEFT'),
        ('ALIGN', (1,0), (1,-1), 'LEFT'),
        ('FONTSIZE', (0,0), (-1,-1), 11),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey)
    ]))
    
    story.append(totals_table)
    story.append(Spacer(1, 20))
    
    columns = ['YEAR', 'MONTH', 'OLD BASIC<br/>RATE', 'OLD PAID<br/>BASIC', 'PAID<br/>BASIC_ADJ', 'REVISED<br/>BASIC RATE', 
              'BASIC<br/>ARREAR', 'DA<br/>ARREAR', 'PERKS<br/>ARREAR', 'CFA<br/>ARREAR', 'HRA<br/>ARREAR', 
              'ENCASH<br/>ARREAR', 'GROSS<br/>ARREAR', 'PF<br/>ARREAR', 'FP<br/>ARREAR', '7PCT<br/>ARREAR', 
              '2PCT<br/>ARREAR', 'TOTAL<br/>DEDUCT', 'NET<br/>ARREAR']
    
    col_widths = [10*mm, 10*mm, 20*mm, 18*mm, 16*mm, 22*mm, 18*mm, 18*mm, 16*mm, 16*mm, 16*mm, 
                 18*mm, 20*mm, 16*mm, 16*mm, 16*mm, 16*mm, 18*mm, 24*mm]
    
    header_data = [Paragraph(f"<b>{col}</b>", header_style) for col in columns]
    data = [header_data]
    
    for _, row in group.iterrows():
        row_data = [
            str(int(row['YEAR'])), str(int(row['MONTH'])),
            f"{row['BASIC_RATE']:.0f}", f"{row['OLD_PAID_BASIC']:.0f}",
            f"{row.get('BASIC_ADJ', 0):.0f}", f"{row['REVISED_BASIC_RATE']:.0f}",
            f"{row['BASIC_ARREAR']:.0f}", f"{row['DA_ARREAR']:.0f}",
            f"{row['PERKS_ARREAR']:.0f}", f"{row['CFA_ARREAR']:.0f}",
            f"{row['HRA_ARREAR']:.0f}", f"{row['ENCASH_ARREAR']:.0f}",
            f"{row['GROSS_ARREAR']:.0f}", f"{row['PF_ARREAR']:.0f}",
            f"{row['FP_ARREAR']:.0f}", f"{row['7PCT_ARREAR']:.0f}",
            f"{row['2PCT_ARREAR']:.0f}", f"{row['TOTAL_DEDUCTION']:.0f}",
            f"{row['NET_ARREAR']:.0f}"
        ]
        data.append(row_data)
    
    total_row = ['TOTAL', '','', f"{group['OLD_PAID_BASIC'].sum():.0f}",
                f"{group.get('BASIC_ADJ', pd.Series([0]*len(group), index=group.index)).sum():.0f}",'', 
                f"{group['BASIC_ARREAR'].sum():.0f}", f"{group['DA_ARREAR'].sum():.0f}",
                f"{group['PERKS_ARREAR'].sum():.0f}", f"{group['CFA_ARREAR'].sum():.0f}",
                f"{group['HRA_ARREAR'].sum():.0f}", f"{group['ENCASH_ARREAR'].sum():.0f}",
                f"{group['GROSS_ARREAR'].sum():.0f}", f"{group['PF_ARREAR'].sum():.0f}",
                f"{group['FP_ARREAR'].sum():.0f}", f"{group['7PCT_ARREAR'].sum():.0f}",
                f"{group['2PCT_ARREAR'].sum():.0f}", f"{group['TOTAL_DEDUCTION'].sum():.0f}",
                f"{group['NET_ARREAR'].sum():.0f}"]
    data.append(total_row)
    
    table = Table(data, colWidths=col_widths, repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#2E86AB")),
        ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('ALIGN', (0,0), (-1,0), 'CENTER'),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,0), 9),
        ('BOTTOMPADDING', (0,0), (-1,0), 12),
        ('ROWBACKGROUNDS', (0,1), (-1,-2), [colors.HexColor("#F8F9FA"), colors.white]),
        ('FONTSIZE', (0,1), (-1,-2), 9),
        ('ALIGN', (0,1), (1,-2), 'CENTER'),
        ('ALIGN', (2,1), (-1,-2), 'RIGHT'),
        ('BACKGROUND', (0,-1), (-1,-1), colors.HexColor("#F39C12")),
        ('FONTNAME', (0,-1), (-1,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,-1), (-1,-1), 10),
        ('ALIGN', (0,-1), (-1,-1), 'RIGHT'),
        ('GRID', (0,0), (-1,-1), 0.6, colors.black),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('LEFTPADDING', (0,0), (-1,-1), 4),
        ('RIGHTPADDING', (0,0), (-1,-1), 4),
    ]))
    
    story.append(table)
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()

def generate_bulk_a3_pdfs(sheet2, name_map):
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        total_emps = len(sheet2['EMP_CODE'].unique())
        for i, (emp_code, group_data) in enumerate(sheet2.groupby('EMP_CODE')):
            emp_name = name_map.get(emp_code, "Unknown")
            safe_name = emp_name.replace(" ", "_")
            pdf_bytes = generate_professional_a3_pdf(group_data, emp_code, safe_name)
            zip_file.writestr(f"{emp_code}_{safe_name}.pdf", pdf_bytes)
            st.success(f"✓ {i+1}/{total_emps}: {emp_code}{' - ' + safe_name }")
    zip_buffer.seek(0)
    st.download_button("⬇️ Download All A3 PDFs", data=zip_buffer.getvalue(), 
                     file_name="all_a3_reports.zip", mime="application/zip")

st.title("🏭 Excel Updater - Professional A3 Arrears Reports")
uploaded_file = st.file_uploader("📂 Upload Excel file", type=["xlsx"])

if uploaded_file is not None:
    with st.spinner("🔄 Processing..."):
        try:
            xls = pd.ExcelFile(uploaded_file)
            sheet1_raw = pd.read_excel(xls, "Sheet1")
            sheet2_raw = pd.read_excel(xls, "Sheet2")
            
            sheet1 = process_sheet1_safe(sheet1_raw)
            sheet2 = sheet2_raw.copy()
            sheet2.columns = sheet2.columns.str.strip()
            
            numeric_cols = ['YEAR', 'MONTH', 'BASIC', 'BASIC_ADJ', 'VDA', 'VDA_ADJ', 'PERK_ADJ', 
                           'HRA', 'LV_ENCASH', 'COAL_FLD_ALL', 'BASIC_RATE']
            for col in numeric_cols:
                if col in sheet2.columns:
                    sheet2[col] = pd.to_numeric(sheet2[col], errors='coerce').fillna(0)
            
            sheet2['YEAR'] = sheet2['YEAR'].apply(safe_int_convert).fillna(0).astype(int)
            sheet2['MONTH'] = sheet2['MONTH'].apply(safe_int_convert).fillna(0).astype(int)
            sheet2 = sheet2[(sheet2['YEAR'] > 0) & (sheet2['MONTH'] > 0) & (sheet2['MONTH'] <= 12)]
            
            notional_dict = defaultdict(dict)
            min_date_per_emp = {}
            
            for _, row in sheet1.iterrows():
                emp = str(row["EMP_CODE"])
                y = safe_int_convert(row["YEAR"])
                m = safe_int_convert(row["MONTH"])
                nb = float(row["NOTIONAL BASIC"])
                
                if y is not None and m is not None:
                    key = (y, m)
                    notional_dict[emp][key] = nb
                    if emp not in min_date_per_emp or key < min_date_per_emp[emp]:
                        min_date_per_emp[emp] = key
            
            sheet3 = generate_sheet3_safe(notional_dict, min_date_per_emp)
            
            lookup = {(str(row['EMP_CODE']), row['YEAR'], row['MONTH']): row['REVISED_BASIC_RATE'] 
                     for _, row in sheet3.iterrows()}
            
            sheet2['REVISED_BASIC_RATE'] = sheet2.apply(
                lambda row: lookup.get((str(row['EMP_CODE']), row['YEAR'], row['MONTH']), 0.0), axis=1
            )
            
            calc_cols = ['PENSION_7_PCNT', 'PENSION_TWO_PCNT']
            for col in calc_cols:
                if col in sheet2.columns:
                    sheet2[col] = pd.to_numeric(sheet2[col], errors='coerce').fillna(0.0)
            
            sheet2['OLD_PAID_BASIC'] = (sheet2['BASIC'] + sheet2['BASIC_ADJ']).round(2)
            sheet2['BASIC_FACTOR'] = sheet2.apply(lambda row: row['REVISED_BASIC_RATE'] / row['BASIC_RATE'] if row['BASIC_RATE'] != 0 else 0.0, axis=1)
            sheet2['BASIC_PAYMENT_NEW'] = sheet2.apply(lambda row: row['OLD_PAID_BASIC'] * row['BASIC_FACTOR'] if row['OLD_PAID_BASIC'] * row['BASIC_FACTOR'] > 0 else 0.0, axis=1)
            sheet2['BASIC_ARREAR'] = sheet2.apply(lambda row: max(row['BASIC_PAYMENT_NEW'] - row['OLD_PAID_BASIC'], 0), axis=1)
            
            sheet2['VDA_SUM'] = (sheet2['VDA'] + sheet2['VDA_ADJ']).astype(float)
            sheet2['DA_FACTOR'] = sheet2.apply(lambda row: row['VDA_SUM'] / row['OLD_PAID_BASIC'] if row['OLD_PAID_BASIC'] != 0 else 0.0, axis=1)
            sheet2['DA_ARREAR'] = sheet2['BASIC_ARREAR'] * sheet2['DA_FACTOR']
            
            sheet2['PERKS_FACTOR'] = sheet2.apply(lambda row: row['PERK_ADJ'] / row['OLD_PAID_BASIC'] if row['OLD_PAID_BASIC'] != 0 else 0.0, axis=1)
            sheet2['PERKS_ARREAR'] = sheet2['BASIC_ARREAR'] * sheet2['PERKS_FACTOR']
            sheet2['CFA_FACTOR'] = sheet2.apply(lambda row: row['COAL_FLD_ALL'] / row['OLD_PAID_BASIC'] if row['OLD_PAID_BASIC'] != 0 else 0.0, axis=1)
            sheet2['CFA_ARREAR'] = sheet2['BASIC_ARREAR'] * sheet2['CFA_FACTOR']
            sheet2['HRA_FACTOR'] = sheet2.apply(lambda row: row['HRA'] / row['OLD_PAID_BASIC'] if row['OLD_PAID_BASIC'] != 0 else 0.0, axis=1)
            sheet2['HRA_ARREAR'] = sheet2['BASIC_ARREAR'] * sheet2['HRA_FACTOR']
            sheet2['ENCASH_ARREAR'] = (sheet2['BASIC_FACTOR'] * sheet2['LV_ENCASH']) - sheet2['LV_ENCASH']
            sheet2['GROSS_ARREAR'] = (sheet2['BASIC_ARREAR'] + sheet2['DA_ARREAR'] + sheet2['PERKS_ARREAR'] + 
                                    sheet2['CFA_ARREAR'] + sheet2['HRA_ARREAR'] + sheet2['ENCASH_ARREAR'])
            
            def calc_pf_arrear(row):
                arrear_sum = row['BASIC_ARREAR'] + row['DA_ARREAR']
                return float(arrear_sum * 0.1084) if row['YEAR'] < 2017 or (row['YEAR'] == 2017 and row['MONTH'] <= 9) else float(arrear_sum * 0.12)
            
            def calc_fp_arrear(row):
                arrear_sum = row['BASIC_ARREAR'] + row['DA_ARREAR']
                return float(arrear_sum * 0.0116) if row['YEAR'] < 2017 or (row['YEAR'] == 2017 and row['MONTH'] <= 9) else 0.0
            
            sheet2['PF_ARREAR'] = sheet2.apply(calc_pf_arrear, axis=1)
            sheet2['FP_ARREAR'] = sheet2.apply(calc_fp_arrear, axis=1)
            sheet2['7PCT_ARREAR'] = sheet2.apply(lambda row: float((row['BASIC_ARREAR'] + row['DA_ARREAR']) * 0.07) if row['PENSION_7_PCNT'] > 0 else 0.0, axis=1)
            sheet2['2PCT_ARREAR'] = sheet2.apply(lambda row: float((row['BASIC_ARREAR'] + row['DA_ARREAR']) * 0.02) if row['PENSION_TWO_PCNT'] > 0 else 0.0, axis=1)
            sheet2['TOTAL_DEDUCTION'] = (sheet2['PF_ARREAR'] + sheet2['FP_ARREAR'] + sheet2['7PCT_ARREAR'] + sheet2['2PCT_ARREAR'])
            sheet2['NET_ARREAR'] = sheet2['GROSS_ARREAR'] - sheet2['TOTAL_DEDUCTION']
            
            numeric_cols_final = ['BASIC_ARREAR', 'DA_ARREAR', 'PERKS_ARREAR', 'CFA_ARREAR', 'HRA_ARREAR', 
                                'ENCASH_ARREAR', 'GROSS_ARREAR', 'PF_ARREAR', 'FP_ARREAR', '7PCT_ARREAR', 
                                '2PCT_ARREAR', 'TOTAL_DEDUCTION', 'NET_ARREAR']
            for col in numeric_cols_final:
                if col in sheet2.columns:
                    sheet2[col] = sheet2[col].round(2)
            
            sheet2 = sheet2[sheet2['NET_ARREAR'] > 0].copy()
            st.success(f"✅ COMPLETE! Sheet1: {len(sheet1)}, Sheet2: {len(sheet2)}, Sheet3: {len(sheet3)}")
            
        except Exception as e:
            st.error(f"❌ CRITICAL ERROR: {str(e)}")
            st.stop()

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        sheet1.to_excel(writer, sheet_name="Sheet1_Clean", index=False)
        sheet2.to_excel(writer, sheet_name="Sheet2", index=False)
        sheet3.to_excel(writer, sheet_name="Sheet3", index=False)
    output.seek(0)
    st.download_button("⬇️ Download Excel", data=output, file_name="arrears_updated.xlsx")

    if len(sheet2) > 0:
        name_map = sheet2.groupby('EMP_CODE')['EMP_NAME'].first().to_dict()
        emp_codes = sorted(sheet2['EMP_CODE'].unique())
        
        search_term = st.text_input("🔍 Search EMP_CODE or Name")
        filtered_emps = [emp for emp in emp_codes 
                        if str(emp).startswith(search_term) or 
                        str(name_map.get(emp, '')).lower().find(search_term.lower()) != -1]
        
        selected_emp = st.selectbox("👤 Select Employee", filtered_emps, 
                                   format_func=lambda x: f"{x} - {name_map.get(x, 'Unknown')}")
        
        col1, col2 = st.columns([3,1])
        with col2:
            if st.button("📦 Download All A3 PDFs (ZIP)", type="primary"):
                generate_bulk_a3_pdfs(sheet2, name_map)

        if selected_emp:
            group = sheet2[sheet2['EMP_CODE'] == selected_emp].copy()
            emp_name = name_map.get(selected_emp, "Unknown")
            display_employee_report(group, selected_emp, emp_name)
            safe_name = emp_name.replace(" ", "_")
            pdf_bytes = generate_professional_a3_pdf(group, selected_emp, safe_name)
            st.download_button("⬇️ A3 PDF", data=pdf_bytes, file_name=f"{selected_emp}_{safe_name}.pdf", mime="application/pdf")
    else:
        st.warning("⚠️ No valid data after processing")

st.markdown(f"---\n*Generated: {datetime.now().strftime('%Y-%m-%d %H:%M IST')}*")