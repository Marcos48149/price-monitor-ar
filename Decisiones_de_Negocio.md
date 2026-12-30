# Estandarizacion de los codigos de producto
Lo que busco aca es lograr estandarizar todos los codigo de productos para facilitar la comparacion de precios entre las distintas tiendas

Problemas con los que me encontre:
Cada tienda tiene una forma distinta de cargar sus producto y de la forma de identificar sus productos, en todos los casos siempre existe el codigo de producto porque es unico de cada articulo, el problema es que cada tienda puede cargar de forma diferente y tener un formato de codigo distinto al de otras tiendas, ejemplo:

- tienda 1 puede NIK-HJ8485-001
- tienda 2 tiene  HJ8485-001
- tienda 3 tiene NIK-HJ8485001
- tienda 4 tiene NIK-HJ8485-001

La solucion que encontre y la decision que tome es estandarizar todos los codigos de la siguiente forma, NIK-HJ8485001, es decir el codigo se compone del acronimo de marca, un guion alto (-) seguido del codigo sin guiones entre los caracteres.
Como logro estandarizar? Usando Regex para extraer del json que llega desde el scrapeador la marca y el codigo como tal. Una vez que tengo esos dos datos, realizo la limpieza (elimino espacios, elimino guiones entre los caracteres), luego realizo la concatenacion de marca, guin y codigo
Para Marcas que contienen espacios como ON RUNNING, solo tomo las 2 primeras letras usando substring(marca,1,2) 