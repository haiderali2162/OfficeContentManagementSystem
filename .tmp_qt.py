import importlib.util, sys
print('PySide6', importlib.util.find_spec('PySide6') is not None)
print('PyQt6', importlib.util.find_spec('PyQt6') is not None)
