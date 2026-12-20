import flet as ft
print('flet', getattr(ft,'__version__','?'))
print('has canvas', hasattr(ft,'canvas'))
if hasattr(ft,'canvas'):
    print([x for x in dir(ft.canvas) if not x.startswith('_')][:40])
print('has GestureDetector', hasattr(ft,'GestureDetector'))
print('has InteractiveViewer', hasattr(ft,'InteractiveViewer'))
print('has Stack', hasattr(ft,'Stack'))
