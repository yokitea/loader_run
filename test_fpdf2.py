from fpdf import FPDF
html = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>LoaderFlow - DIT Report</title>
</head>
<body>
    <div class="header">
        <h1>LoaderFlow DIT Report</h1>
        <div class="project-details">
            <table border="1">
                <tr><td>Project:</td><td>Test</td><td>Director:</td><td>Test</td></tr>
            </table>
        </div>
    </div>
    <h2 style='color: #04d361; font-size: 20px;'>Card: A001</h2>
    <div class="clip-card">
        <div class="clip-info">
            <table border="1">
                <tr><td colspan="4"><strong>A001C001.braw</strong></td></tr>
                <tr><td>Scene:</td><td>1</td><td>Take:</td><td>1</td></tr>
            </table>
        </div>
    </div>
</body></html>"""
pdf = FPDF()
pdf.add_page()
pdf.write_html(html)
pdf.output('test_fpdf2_result.pdf')
