# Privacy page fixes for Meta App Review (draft, 2026-12-15, NOT applied to the site)

Target files: `frontend/en/privacy/index.html` and `frontend/es/privacy/index.html`. Section numbers refer to the
current pages. Apply, then raise the "Last updated" date.

## Why these changes

A reviewer checks that the policy says, in plain words, (1) what data we get from Meta, (2) what we do with it,
(3) who else sees it, (4) how long we keep it, and (5) how a user deletes it. Today's page covers 4 and 5 but treats
Meta as one item in a generic list. Gaps found against what the code really does:

1. **Nothing says what we receive from Meta** (ad accounts, Pages, linked Instagram account, campaigns, results) or
   which permissions we ask for.
2. **Sharing is understated.** The Copilot sends the user's last 7 days of campaign results (which come from Meta) plus
   their brand profile to Anthropic (`ai.chat`, `/api/copilot`). Section 4 only says "prompts and relevant campaign or
   product context". Under Meta's Platform Terms this transfer must be disclosed plainly.
3. **Managed mode is not mentioned.** Our staff can act inside a client's account and, through a shared business
   portfolio and a system token, reach the client's ad account. Reviewers will ask about it.
4. **No statement that Meta data is not sold, not used for advertising to the user's customers, and not used to train
   models.**
5. **Section 10 says processing may happen "in countries other than your own" without naming where.**
6. **Colombian users:** Law 1581 of 2012 (habeas data) rights are not named, and most users are Colombian.

## Replace section 2, bullet "Connected-service information"

EN:
> **Connected-service information:** the platform credentials and identifiers you choose to save, and what those
> platforms return to us for the actions you request. For Meta this is described in section 4A.

ES:
> **Información de servicios conectados:** las credenciales e identificadores de plataformas que decides guardar, y lo que
> esas plataformas nos devuelven para las acciones que solicitas. Para Meta se describe en la sección 4A.

## Add a new section "4A. Information we receive from Meta" (after section 4)

EN:
> <h2>4A. Information we receive from Meta</h2>
> When you choose "Connect with Facebook", Meta asks you to approve permissions. We request only these, for these
> purposes:
> - **ads_management:** create ads in the ad account you select (always paused until you or, for accounts we manage
>   for you, you through an approval request, activate them), pause or resume a campaign and change its daily budget.
> - **ads_read:** read your campaigns and their results (impressions, clicks, spend and conversions), account currency
>   and minimum budgets, to show your dashboard, import your existing campaigns and give you recommendations.
> - **business_management:** list the ad accounts you can access through your Business portfolio, and operate an ad
>   account you have shared with our business portfolio when you ask us to manage your ads.
> - **pages_show_list, pages_read_engagement and instagram_basic:** list your Facebook Pages, read the name of the
>   Page you choose and the Instagram business account linked to it, so your ads run with that identity.
> - **pages_manage_ads:** run your ads as your Page. We never publish organic posts.
>
> We use this information only to provide youradds to you. We do not sell it, we do not use it to build profiles of
> your customers, we do not use it to advertise to you or to others, and we do not use it to train artificial
> intelligence models. We do not read your Page's posts, comments, messages, audiences or your Instagram media. We
> keep the access token encrypted and delete it when you disconnect or remove youradds in Meta (section 6).

ES:
> <h2>4A. Información que recibimos de Meta</h2>
> Cuando eliges «Conectar con Facebook», Meta te pide aprobar permisos. Solo pedimos estos, para estos fines:
> - **ads_management:** crear anuncios en la cuenta publicitaria que elijas (siempre en pausa hasta que tú, o, en las
>   cuentas que administramos por ti, tú mediante una solicitud de aprobación, los actives), pausar o reanudar una
>   campaña y cambiar su presupuesto diario.
> - **ads_read:** leer tus campañas y sus resultados (impresiones, clics, gasto y conversiones), la moneda de la cuenta
>   y los presupuestos mínimos, para mostrar tu panel, importar tus campañas existentes y darte recomendaciones.
> - **business_management:** listar las cuentas publicitarias a las que accedes mediante tu portafolio comercial y operar
>   una cuenta publicitaria que hayas compartido con nuestro portafolio cuando nos pides administrar tus anuncios.
> - **pages_show_list, pages_read_engagement e instagram_basic:** listar tus páginas de Facebook, leer el nombre de la
>   página que elijas y la cuenta de Instagram comercial vinculada, para que tus anuncios salgan con esa identidad.
> - **pages_manage_ads:** publicar tus anuncios como tu página. Nunca publicamos contenido orgánico.
>
> Usamos esta información solo para prestarte youradds. No la vendemos, no la usamos para crear perfiles de tus
> clientes, no la usamos para hacerte publicidad a ti ni a otros, y no la usamos para entrenar modelos de inteligencia
> artificial. No leemos las publicaciones, comentarios, mensajes ni audiencias de tu página, ni el contenido de tu
> Instagram. Guardamos el token de acceso cifrado y lo eliminamos cuando te desconectas o quitas youradds en Meta
> (sección 6).

## Replace section 4, first paragraph (AI)

EN:
> When AI features are enabled, the text you enter (for example prompts, product and brand details) and, for the
> Copilot, a summary of your campaign results from the last 7 days (which includes data we received from Meta) are sent
> to Anthropic to generate copy or answers. Anthropic processes it to provide the response and, under its API terms,
> does not use it to train its models. If you request image or video generation, the relevant prompt and generation
> request is sent to Higgsfield. You choose whether to use these features.

ES:
> Cuando las funciones de IA están activas, el texto que escribes (por ejemplo instrucciones, datos de productos y
> de tu marca) y, para el Copiloto, un resumen de los resultados de tus campañas de los últimos 7 días (que incluye
> datos que recibimos de Meta) se envían a Anthropic para generar textos o respuestas. Anthropic los procesa para dar la
> respuesta y, según los términos de su API, no los usa para entrenar sus modelos. Si pides generación de imágenes o
> video, la instrucción y la solicitud de generación se envían a Higgsfield. Tú decides si usas estas funciones.

## Add to section 8 "Sharing" (new paragraph)

EN:
> **Accounts we manage for you.** If you ask us to manage your ads, our authorized staff can view and operate your
> youradds account and, through the ad account you share with our business portfolio, your Meta ad account. Staff
> actions in your account are recorded in an audit log, you are shown what changed, spending increases need your
> approval unless you allowed otherwise, and you can end management at any time in youradds or by removing us as a
> partner in Meta Business settings.

ES:
> **Cuentas que administramos por ti.** Si nos pides administrar tus anuncios, nuestro personal autorizado puede ver y
> operar tu cuenta de youradds y, mediante la cuenta publicitaria que compartes con nuestro portafolio comercial, tu
> cuenta publicitaria de Meta. Las acciones del personal en tu cuenta quedan en un registro de auditoría, te mostramos
> qué cambió, los aumentos de gasto requieren tu aprobación salvo que lo hayas permitido, y puedes terminar la
> administración en cualquier momento en youradds o quitándonos como socio en la configuración del negocio de Meta.

## Replace section 10 (children and international processing)

EN:
> The Service is intended for business use and is not directed to children under 18. Our servers are in the United
> States (Amazon Web Services, N. Virginia), and our database, authentication, AI, video and email providers process
> information in the United States and other countries where they operate. By using the Service you understand that your
> information is processed outside your country. We rely on the safeguards each provider offers and on applicable law.

ES:
> El Servicio es para uso empresarial y no está dirigido a menores de 18 años. Nuestros servidores están en Estados
> Unidos (Amazon Web Services, N. Virginia), y nuestros proveedores de base de datos, autenticación, IA, video y correo
> procesan información en Estados Unidos y en otros países donde operan. Al usar el Servicio entiendes que tu información
> se procesa fuera de tu país. Nos apoyamos en las garantías que ofrece cada proveedor y en la ley aplicable.

## Add to section 9 (rights), Spanish page only, or both

ES:
> Si estás en Colombia, la Ley 1581 de 2012 te da derecho a conocer, actualizar y rectificar tus datos, a pedir prueba de
> tu autorización, a ser informado del uso que damos a tus datos, a revocar la autorización y pedir la supresión de tus
> datos, y a presentar quejas ante la Superintendencia de Industria y Comercio. Escríbenos a contact@youradds.co y
> respondemos dentro de los plazos legales.

EN:
> If you are in Colombia, Law 1581 of 2012 gives you the right to know, update and correct your data, to ask for proof of
> your authorization, to be told how we use your data, to revoke your authorization and request deletion, and to
> complain to the Superintendence of Industry and Commerce. Write to contact@youradds.co and we will answer within the
> legal deadlines.

## Section 6, bullet on connections: one correction

Current: "Imported campaign history is deleted when you ask us to delete your data". Meta's data-deletion callback
today removes the saved connection and the ownership links, and leaves the imported campaign history (by design, see
`docs/multiuser-meta-plan.md`). A reviewer who tests the callback will see the history is still there. Either:
(a) keep the text as it is and make sure the data-deletion page says so, or (b) change the callback to delete the
imported Meta campaigns of that Facebook user too. Recommended: (b) for data that came from Meta, because it makes
the policy and the behaviour match with no caveat. Ask me to build it.

## Confirm before publishing

- "Does not use it to train its models" for Anthropic and the Higgsfield statement depend on the providers' current
  terms; check them on the day you publish.
- Server location: EC2 is in us-east-1 as far as I know; confirm. The database region (Supabase) is not in the repo,
  check it and name it if you want to be specific.
- The Colombian-law paragraph is general information, not legal advice. Have a lawyer read it with the rest.
- Every claim in 4A must stay true: if a new permission or a new use of Meta data is added, update the page first.
