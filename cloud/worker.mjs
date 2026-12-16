const work = 'Ish hisobotlari', ledger = 'Kirim va chiqimlar', debts = 'Qarzlar'
const owe = 'Men qarzdorman', owed = 'Menga qarzdorlar'
const branches = ['Imanta','Āgenskalns','Pļavnieki']
const sample = '15/12/2026\nImanta\nNal 165\nKarta 69,35\nKopa 234,35\nSherzod 50-30'
const menu = {keyboard:[['Chiqim','Kirim'],['Ish hisoboti','Qarzlar','Xulosa']],resize_keyboard:true}
const buttons = (...rows) => ({inline_keyboard:rows.map(row=>row.map(([text,callback_data])=>({text,callback_data})))})
const rich = value => value ? [{text:{content:value}}] : []
const select = name => ({select:{name}})
const number = cents => ({number:cents/100})
const eur = n => (n/100).toFixed(2).replace('.',',')+' EUR'
const label = day => day.split('-').reverse().join('/')
const sum = (rows,fn) => rows.reduce((total,row)=>total+fn(row),0)
const clock = new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Riga',dateStyle:'short',timeStyle:'short'})
const local = () => clock.format(new Date())
const today = () => local().slice(0,10)
const shift = (day,n) => new Date(Date.parse(day)+n*86400000).toISOString().slice(0,10)
const previous = day => shift(day.slice(0,7)+'-01',-1).slice(0,7)
class Invalid extends Error {}
function check(ok,msg){if(!ok) throw new Invalid(msg)}
function date(value){
  if(!value) return today()
  const day=value.includes('/')?label(value.replaceAll('/','-')).replaceAll('/','-'):value
  check(/^\d{4}-\d\d-\d\d$/.test(day)&&Number.isFinite(Date.parse(day))&&shift(day,0)===day&&day<=today(),'Sanani 15/12/2026 shaklida yozing.')
  return day
}
function cents(value,zero=false){
  check(/^\d{1,9}([,.]\d{1,2})?$/.test(value),'Summani 12,50 shaklida yozing.')
  const n=Math.round(Number(value.replace(',','.'))*100)
  check(zero||n>0,'Summa noldan katta bo‘lsin.')
  return n
}
function category(note){
  const rules={'Transport':'taksi taxi avtobus tramvay benzin yoqilg‘i bolt','Oziq-ovqat':'ovqat non lidl rimi maxima restoran kafe oziq','Uy-joy':'ijara kommunal elektr suv','Sog‘liq':'dori dorixona shifokor apteka','Aloqa':'internet telefon tele2 bite'}
  const words=note.toLowerCase().split(/[\s,.;!]+/)
  return Object.keys(rules).find(key=>rules[key].split(' ').some(word=>words.includes(word)))||'Boshqa'
}
function parseWork(text){
  const clean=s=>s.toLowerCase().normalize('NFD').replace(/\p{M}/gu,'')
  const found=branches.filter(b=>clean(text).split(/\W+/).includes(clean(b)))
  const values={}
  for(const line of text.split('\n').slice(1)){
    const match=line.trim().match(/^(nal|karta|kopa|sherzod)\s*[:=]?\s*(.*)$/i)
    if(!match) continue
    const key=match[1].toLowerCase()
    check(!(key in values),'Takroriy qator: '+key)
    values[key]=clean(match[2]).replace(/\s+(imanta|agenskalns|plavnieki)$/,'')
  }
  check(Object.keys(values).length===4,'Hisobot namunasi\n'+sample)
  const [nal,karta,kopa]=['nal','karta','kopa'].map(k=>cents(values[k],true))
  check(nal+karta===kopa,'Nal + Karta va Kopa farqi '+eur(Math.abs(nal+karta-kopa))+'. Tuzatib yuboring.')
  const pay=values.sherzod.split(/\s*[-–—]\s*/).map(s=>cents(s,true))
  check(pay.length<=2&&pay[0]>=(pay[1]||0),'Ish haqini tekshiring.')
  return {source:work,day:date(text.split(/\s/)[0]),branch:found.length===1?found[0]:'',nal,karta,kopa,expected:pay[0],received:pay[1]||0,raw:text}
}
function decode(row){
  const p=row.properties
  const text=k=>(p[k]?.rich_text||p[k]?.title||[]).map(t=>t.plain_text).join('')
  const amt=k=>Math.round((p[k]?.number||0)*100)
  return {id:row.id,day:p['Sana']?.date?.start,key:text('Bot kaliti'),person:text('Nomi'),kind:p.Tur?.select?.name,
    amount:amt('Summa'),category:text('Toifa'),branch:p.Filial?.select?.name,nal:amt('Nal'),karta:amt('Karta'),kopa:amt('Kopa'),
    expected:amt('Olish kerak'),received:amt('O‘sha kuni olingan'),direction:p['Yo‘nalish']?.select?.name,
    opening:p['Boshlang‘ich qoldiq']?.checkbox,link:p['Ish kuni']?.relation[0]?.id||p.Qarz?.relation[0]?.id}
}
function properties(d,key){
  const p={Nomi:{title:rich(d.person||d.note||d.day+' · '+d.branch)},Sana:{date:{start:d.day}},'Bot kaliti':{rich_text:rich(key)}}
  if(d.source===work) return {...p,Filial:select(d.branch),Nal:number(d.nal),Karta:number(d.karta),Kopa:number(d.kopa),
    'Olish kerak':number(d.expected),'O‘sha kuni olingan':number(d.received),'Asl hisobot':{rich_text:(d.raw.match(/[\s\S]{1,1700}/gu)||[]).flatMap(rich)}}
  p.Summa=number(d.amount)
  if(d.source===debts) return {...p,'Yo‘nalish':select(d.direction),'Boshlang‘ich qoldiq':{checkbox:d.opening}}
  if(d.link) p[d.kind==='Ish haqi'?'Ish kuni':'Qarz']={relation:[{id:d.link}]}
  return {...p,Tur:select(d.kind),Izoh:{rich_text:rich(d.note)},Toifa:{rich_text:rich(d.category)}}
}
function balances(rows,entries){
  const paid=new Map()
  for(const e of entries) if(e.link) paid.set(e.link,(paid.get(e.link)||0)+e.amount)
  return rows.map(r=>{
    const total=(r.received||0)+(paid.get(r.id)||0)
    return {...r,total,due:(r.expected||r.amount||0)-total}
  })
}
function summary(month,days,loans,entries){
  const included=r=>r.day.slice(0,7)<=month
  const current=r=>r.day.startsWith(month)
  const history=entries.filter(included)
  const jobs=balances(days.filter(included),history), period=jobs.filter(current)
  const accounts=balances(loans.filter(included),history)
  let income=sum(period,r=>r.received),expense=0,inflow=0,outflow=0
  const categories=new Map()
  for(const r of accounts.filter(current)){
    if(!r.opening){if(r.direction===owe) inflow+=r.amount; else outflow+=r.amount}
  }
  for(const e of history.filter(current)){
    if(e.kind==='Chiqim'){
      expense+=e.amount
      categories.set(e.category,(categories.get(e.category)||0)+e.amount)
    }else if(e.kind==='Qarz to‘lovi'){
      const loan=accounts.find(a=>a.id===e.link)
      if(loan?.direction===owe) outflow+=e.amount
      if(loan?.direction===owed) inflow+=e.amount
    }else if(['Kirim','Ish haqi'].includes(e.kind)) income+=e.amount
  }
  return [month+' · Oylik xulosa','Daromad '+eur(income),'Chiqim '+eur(expense),
    ...Array.from(categories,([k,v])=>k+' · '+eur(v)),'Farq '+eur(income-expense),
    'Ish kunlari '+period.length,'Ish aylanmasi '+eur(sum(period,r=>r.kopa)),
    'Ishlab topilgan '+eur(sum(period,r=>r.expected)),'To‘lanmagan ish haqi '+eur(sum(jobs,r=>r.due)),
    'Qarz bo‘yicha pul harakati','Kelgan '+eur(inflow)+' · Ketgan '+eur(outflow),
    'Sof pul harakati '+eur(income-expense+inflow-outflow),
    ...[owe,owed].map(dir=>dir+' '+eur(sum(accounts.filter(r=>r.direction===dir),r=>r.due)))].join('\n')
}
function details(r){
  return [label(r.day)+' · '+r.branch,'Nal '+eur(r.nal)+' · Karta '+eur(r.karta),'Kopa '+eur(r.kopa),
    'Olish kerak '+eur(r.expected),'Olingan '+eur(r.total),'Qoldiq '+eur(r.due),
    r.due===0?'Money get':r.total?'Partially paid':'Money not get'].join('\n')
}
export class Finance {
  constructor(ctx,env){
    this.db=ctx.storage.kv
    this.env=env
    this.sources=JSON.parse(env.SOURCES)
    this.queue=Promise.resolve()
  }
  async notion(path,body,method='POST'){
    const res=await fetch('https://api.notion.com/v1/'+path,{method,headers:{
      Authorization:'Bearer '+this.env.NOTION_TOKEN,'Notion-Version':'2026-12-01','Content-Type':'application/json'},body:JSON.stringify(body)})
    if(!res.ok) throw new Error('Notion '+res.status)
    return res.json()
  }
  async rows(source,filter){
    const rows=[]
    let cursor
    do{
      const dated={property:'Sana',date:{is_not_empty:true}}
      const data=await this.notion('data_sources/'+this.sources[source]+'/query',{filter:filter?{and:[dated,filter]}:dated,start_cursor:cursor})
      for(const item of data.results){
        const row=item.properties?.Sana ? item : await this.notion('pages/'+item.id,undefined,'GET')
        if(!row.properties?.Sana?.date) throw new Error('Missing date '+source)
        rows.push(decode(row))
      }
      cursor=data.next_cursor||undefined
    }while(cursor)
    return rows
  }
  async list(source){
    const [rows,entries]=await Promise.all([this.rows(source),this.rows(ledger,{property:'Tur',select:{equals:source===work?'Ish haqi':'Qarz to‘lovi'}})])
    return balances(rows,entries)
  }
  async monthly(month){
    check(/^\d{4}-(0[1-9]|1[012])$/.test(month)&&month<=today().slice(0,7),'Masalan, /summary 2026-12')
    return summary(month,...await Promise.all([work,debts,ledger].map(k=>this.rows(k))))
  }
  async telegram(method,body){
    const res=await fetch('https://api.telegram.org/bot'+this.env.TELEGRAM_BOT_TOKEN+'/'+method,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
    if(!res.ok) throw new Error('Telegram '+res.status)
    return res.json()
  }
  async say(text,reply_markup){
    while(text.length>3900){
      const cut=text.lastIndexOf('\n',3900)>0?text.lastIndexOf('\n',3900):3900
      await this.say(text.slice(0,cut))
      text=text.slice(cut).trimStart()
    }
    await this.telegram('sendMessage',{chat_id:this.env.TELEGRAM_OWNER_ID,text,reply_markup})
  }
  async preview(key,d){
    this.db.put('draft:'+key,d)
    this.db.delete('flow')
    const cancel=['Bekor qilish','cancel:'+key]
    let text=label(d.day)+' · '
    if(d.source===work){
      if(!d.branch) return this.say('Filialni tanlang',buttons(...branches.map((b,i)=>[[b,'branch:'+key+':'+i]]),[cancel]))
      text=(d.old?'Hisobotni yangilash\n':'')+details({...d,total:d.received+d.later,due:d.expected-d.received-d.later})
    }else{
      text+=[d.direction||d.kind,d.person||d.note,eur(d.amount),d.category,d.opening?'Boshlang‘ich qoldiq':''].filter(Boolean).join(' · ')
    }
    await this.say(text,buttons([['Saqlash','save:'+key],cancel]))
  }
  async save(key,d){
    const draftKey='draft:'+key
    const existing=await this.rows(d.source,{property:'Bot kaliti',rich_text:{equals:key}})
    if(!existing.length){
      check(!d.pending,'Natija noaniq. Notion’da Bot kaliti '+key+' ni tekshiring.')
      if(d.source===work){
        check(d.branch,'Filialni tanlang.')
        const row=(await this.list(work)).find(r=>r.day===d.day)
        check((row?.key||'')===d.version&&(row?.id||'')===d.old,'Hisobot o‘zgargan. Qayta yuboring.')
        check(d.received+(row?row.total-row.received:0)<=d.expected,'Olingan summa ish haqidan katta.')
      }
      if(d.link){
        const row=(await this.list(d.kind==='Ish haqi'?work:debts)).find(r=>r.id===d.link)
        check(row&&row.due>=d.amount&&row.day<=d.day,'Qoldiq yoki to‘lov sanasini tekshiring.')
      }
      const fields=properties(d,key)
      if(d.old) await this.notion('pages/'+d.old,{properties:fields},'PATCH')
      else{
        this.db.put(draftKey,{...d,pending:true})
        try{
          await this.notion('pages',{parent:{data_source_id:this.sources[d.source]},properties:fields})
        }catch(error){
          if(/^Notion 4(00|01|03|04|29)$/.test(error.message)) this.db.put(draftKey,d)
          throw error
        }
      }
    }
    this.db.delete(draftKey)
    await this.say('Notion’ga saqlandi.')
  }
  async callback(data){
    const [cmd,key,arg]=data.split(':')
    if(cmd==='month') return this.say(await this.monthly(key))
    if(cmd==='debts'||cmd==='repay_page'){
      const direction=key==='owe'?owe:owed
      const rows=(await this.list(debts)).filter(r=>r.direction===direction&&r.due>0)
      const opts=[[['Yangi qarz','debt_new:'+key+':new'],['Boshlang‘ich qoldiq','debt_new:'+key+':opening']]]
      if(cmd==='repay_page'){
        const start=Number(arg)*8
        const choices=rows.slice(start,start+8).map(r=>[[r.person.slice(0,25)+' · '+label(r.day)+' · '+eur(r.due),'repay:'+r.id]])
        if(start+8<rows.length) choices.push([['Keyingi','repay_page:'+key+':'+(Number(arg)+1)]])
        choices.push([['Orqaga','debts:'+key]])
        return this.say('Qarzni tanlang',buttons(...choices))
      }
      if(rows.length) opts.push([['To‘lov qo‘shish','repay_page:'+key+':0']])
      return this.say([direction+' · '+eur(sum(rows,r=>r.due)),...rows.map(r=>r.person+' · '+label(r.day)+'\nBoshlang‘ich '+eur(r.amount)+' · Qaytarilgan '+eur(r.total)+' · Qoldiq '+eur(r.due))].join('\n'),buttons(...opts))
    }
    if(cmd==='debt_new'){
      this.db.put('flow',{direction:key==='owe'?owe:owed,opening:arg==='opening'})
      return this.say('Ism | summa | sana yozing. Masalan, Ali | 100 | 15/12/2026')
    }
    if(cmd==='repay'){
      const loan=(await this.list(debts)).find(r=>r.id===key&&r.due>0)
      check(loan,'Ochiq qarz topilmadi.')
      this.db.put('flow',{loan})
      return this.say(loan.person+' · Qoldiq '+eur(loan.due)+'\nSumma va ixtiyoriy sana yozing.')
    }
    const d=this.db.get('draft:'+key)
    check(d,'Bu tugma eskirgan yoki yozuv saqlangan.')
    if(cmd==='save') return this.save(key,d)
    check(!d.pending,'Avval Notion’dagi yozuvni tekshiring.')
    if(cmd==='cancel'){
      this.db.delete('draft:'+key)
      return this.say('Bekor qilindi.')
    }
    if(cmd==='branch'&&!d.branch&&branches[arg]) return this.preview(key,{...d,branch:branches[arg]})
  }
  async message(text,key){
    const flow=this.db.get('flow')||{}
    const [cmd,...args]=text.split(/\s+/)
    if(['/start','/help','/cancel','Qarzlar','Xulosa','Kirim','Chiqim','Ish hisoboti'].includes(text)) this.db.delete('flow')
    if(['/start','/help','/cancel'].includes(cmd)) return this.say('Kirim yoki chiqimni yozing. Masalan, chiqim 12,50 taksi\n/kun 15/12/2026\n/summary 2026-12\nishhaqi 15/12/2026 20\n\n'+sample,menu)
    if(text==='Ish hisoboti') return this.say(sample)
    if(text==='Xulosa') return this.say('Oyni tanlang yoki /summary 2026-12 yozing.',buttons([['Joriy oy','month:'+today().slice(0,7)],['Oldingi oy','month:'+previous(today())]]))
    if(cmd==='/summary') return this.say(await this.monthly(args[0]||today().slice(0,7)))
    if(text==='Qarzlar') return this.say('Qarzlar',buttons([[owe,'debts:owe'],[owed,'debts:owed']]))
    if(cmd==='/kun'||cmd==='ishhaqi'){
      const day=date(args[0])
      const row=(await this.list(work)).find(r=>r.day===day)
      check(row,'Ish hisoboti topilmadi.')
      if(cmd==='/kun') return this.say(details(row))
      check(args.length===2||args.length===3,'ishhaqi 15/12/2026 20')
      return this.payment(key,row,args.slice(1),'Ish haqi',label(day)+' · '+row.branch)
    }
    if(/^\d+[/-]/.test(text)&&text.includes('\n')){
      const draft=parseWork(text)
      const old=(await this.list(work)).find(r=>r.day===draft.day)
      return this.preview(key,{...draft,old:old?.id||'',version:old?.key||'',later:old?old.total-old.received:0})
    }
    const kind=['Kirim','Chiqim'].find(k=>k.toLowerCase()===cmd.toLowerCase())
    if(kind&&!args.length){
      this.db.put('flow',{kind})
      return this.say('Summa va izohni yozing. Masalan, 12,50 taksi.')
    }
    if(kind||flow.kind){
      const parts=kind?args:[cmd,...args]
      const day=parts[0]?.match(/[/-]/)?date(parts.shift()):today()
      const amount=cents(parts.shift()),note=parts.join(' ')
      check(note&&note.length<=250,'Izoh yozing.')
      return this.preview(key,{source:ledger,kind:kind||flow.kind,amount,note,day,category:(kind||flow.kind)==='Chiqim'?category(note):''})
    }
    if(flow.direction){
      const fields=text.split('|').map(s=>s.trim())
      const [person,value,day]=fields
      check(person&&person.length<=120&&fields.length<=3,'Ali | 100 | 15/12/2026')
      return this.preview(key,{...flow,source:debts,person,amount:cents(value),day:date(day)})
    }
    if(flow.loan) return this.payment(key,flow.loan,[cmd,...args],'Qarz to‘lovi',flow.loan.person)
    return this.say('Menyudan tanlang yoki /help yuboring.',menu)
  }
  payment(key,row,args,kind,note){
    const amount=cents(args[0]),day=date(args[1])
    check(args.length<=2&&day>=row.day&&amount<=row.due,'To‘lov sanasi yoki summasini tekshiring. Qoldiq '+eur(row.due))
    return this.preview(key,{source:ledger,link:row.id,kind,note,amount,day})
  }
  async schedule(){
    const stamp=local(),day=stamp.slice(0,10),hour=Number(stamp.slice(11,13))
    const monday=new Date(day).getUTCDay()===1
    const monthly=day.endsWith('-01')&&hour>=9
    for(const period of [monthly?'month':'',monday&&hour>=19?'week':''].filter(Boolean)){
      const key=period+day
      if(this.db.get(key)) continue
      let text
      if(period==='month') text=await this.monthly(previous(day))
      else{
        const rows=(await this.list(work)).filter(r=>r.due>0)
        if(rows.length) text=['To‘lanmagan ish haqi',...rows.map(r=>label(r.day)+' · '+r.branch+' · '+eur(r.due)),'Jami '+eur(sum(rows,r=>r.due))].join('\n')
      }
      this.db.put(key,true)
      if(text) await this.say(text)
    }
  }
  async process(request){
    const path=new URL(request.url).pathname
    if(path==='/check'){
      try{
      const result=await this.telegram('getMe',{})
      const report=await this.monthly(today().slice(0,7))
      this.db.put('checked',true)
      return Response.json({telegram:result.ok,notion:Boolean(report),time:local(),storage:this.db.get('checked'),version:4})
      }catch(error){
        return Response.json({version:4,ok:false,reason:error.message.slice(0,120),lines:String(error.stack).match(/worker.mjs:\d+:\d+/g)})
      }
    }
    if(path==='/cron'){
      await this.schedule()
      return new Response('ok')
    }
    const update=await request.json()
    const cb=update.callback_query,msg=cb?.message||update.message
    const owner=Number(this.env.TELEGRAM_OWNER_ID)
    if(msg?.chat?.type!=='private'||msg.chat.id!==owner||(cb||msg).from?.id!==owner) return new Response('ok')
    const key='update:'+update.update_id
    if(!this.db.get(key)){
      try{
        if(cb){
          await this.telegram('answerCallbackQuery',{callback_query_id:cb.id}).catch(()=>{})
          await this.callback(cb.data)
        }else if(msg.text) await this.message(msg.text.trim(),String(msg.message_id))
      }catch(error){
        await this.say(error instanceof Invalid?error.message:'Ulanishda xato. Birozdan keyin qayta urinib ko‘ring.')
      }
      this.db.put(key,true)
    }
    return new Response('ok')
  }
  fetch(request){
    const result=this.queue.then(()=>this.process(request))
    this.queue=result.catch(()=>{})
    return result
  }
}
function instance(env){return env.FINANCE.get(env.FINANCE.idFromName('owner'))}
export default {
  async fetch(request,env){
    const path=new URL(request.url).pathname
    if(request.method!=='POST'||!['/check','/telegram'].includes(path)||!env.HOOK_SECRET||
       request.headers.get('X-Telegram-Bot-Api-Secret-Token')!==env.HOOK_SECRET) return new Response('Not found',{status:404})
    try{
      return await instance(env).fetch(request)
    }catch(error){
      if(path==='/check') return Response.json({ok:false,reason:String(error.message).replace(/[A-Za-z0-9_-]{20,}/g,'…').slice(0,160)})
      return new Response('Retry',{status:503})
    }
  },
  async scheduled(event,env){await instance(env).fetch('https://internal/cron',{method:'POST'})}
}
export {parseWork,summary,details,properties,decode,local}
