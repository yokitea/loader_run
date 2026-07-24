try:
    from xhtml2pdf import pisa
    print("SUCCESS pisa imported")
except Exception as e:
    import traceback
    traceback.print_exc()
