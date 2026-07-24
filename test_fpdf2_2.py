from fpdf import FPDF
html = """
<h1 align="center">LoaderFlow DIT Report</h1>
<hr>
<table border="0" width="100%">
    <tr>
        <td><b>Project:</b> Test</td>
        <td><b>Director:</b> Test</td>
    </tr>
    <tr>
        <td><b>Date:</b> 2026</td>
        <td><b>DoP:</b> Test</td>
    </tr>
</table>
<br>
<h2>Card: A001</h2>
<table border="1" width="100%">
    <tr>
        <td width="30%">
            <!-- Image would go here -->
            <b>Image</b>
        </td>
        <td width="70%">
            <b>A001C001.braw</b> (Rating: 5)<br>
            <b>Scene:</b> 1 <b>Take:</b> 1<br>
            <b>Start TC:</b> 01:00 <b>End TC:</b> 01:01<br>
            <b>Format:</b> 4K @ 24fps<br>
            <b>Notes:</b> None
        </td>
    </tr>
</table>
"""
pdf = FPDF()
pdf.add_page()
try:
    pdf.write_html(html)
    pdf.output('test_fpdf2_2.pdf')
    print("Success")
except Exception as e:
    print(f"Error: {e}")
