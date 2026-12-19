import flet as ft
b = ft.OutlinedButton("Hello")
print('text=', getattr(b,'text',None))
print('content=', getattr(b,'content',None))
b.text = 'World'
print('after text=', getattr(b,'text',None), 'content=', getattr(b,'content',None))
try:
    b.content = 'World2'
    print('after content=', getattr(b,'content',None))
except Exception as e:
    print('err', e)
