import flet as ft
for name in ['WebView','Canvas','canvas','CustomControl','PlatformView','FletApp','HtmlElement']:
    print(name, hasattr(ft,name))
