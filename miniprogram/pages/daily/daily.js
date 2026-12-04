const { request, download } = require('../../utils/request');
const { ensureLogin } = require('../../utils/auth');
Page({
  data: { date: '', loading: false, fetching: false, downloading: false, error: '', result: null, items: [] },
  onLoad() { const d=new Date(); this.setData({date:[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')});this.loadMaterials(); },
  onDate(e) { this.setData({date:e.detail.value,result:null,items:[]});this.loadMaterials(); },
  async loadMaterials() {
    if(this.data.loading || this.data.fetching || this.data.downloading)return;
    const date=this.data.date;this.setData({fetching:true,error:'',items:[],result:null});
    try { if(!await ensureLogin()) return;const r=await request({url:'/daily-reports/materials',data:{date},showError:false});if(this.data.date===date)this.setData({items:r.items}); }
    catch(e){this.setData({error:e.message||'读取网站素材失败'});}
    finally{this.setData({fetching:false});}
  },
  async generate() {
    if(this.data.loading||this.data.fetching||this.data.downloading||!this.data.items.length)return;
    this.setData({loading:true,error:''});
    try{if(!await ensureLogin())return;const result=await request({url:'/daily-reports/generate',method:'POST',data:{date:this.data.date},timeout:55000,showError:false});this.setData({result}, () => wx.pageScrollTo({selector: '#daily-result', duration: 250}));}
    catch(e){this.setData({error:e.message||'生成失败，请重试'});}
    finally{this.setData({loading:false});}
  },
  async openWord(){
    if(!this.data.result || !this.data.result.reportId || this.data.downloading)return;
    this.setData({downloading:true,error:''});
    try{const file=await download({url:'/daily-reports/'+this.data.result.reportId+'/download'});await new Promise((resolve,reject)=>wx.openDocument({filePath:file.tempFilePath,fileType:'docx',showMenu:true,success:resolve,fail:reject}));}
    catch(e){this.setData({error:e.message||'Word 打开失败，请重试'});}
    finally{this.setData({downloading:false});}
  },
  copy(){if(this.data.result)wx.setClipboardData({data:this.data.result.fullText});},
  copySource(e){wx.setClipboardData({data:e.currentTarget.dataset.url});}
});
