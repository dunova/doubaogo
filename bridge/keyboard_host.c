#include <windows.h>
typedef void (*Ensure)(void);
typedef void (*Focus)(const char *,const char *);
typedef void (*One)(const char *);
typedef void (*Show)(const char *,int);
typedef int (*Down)(const char *,unsigned int,UINT_PTR,const char *);
typedef int (*Up)(const char *,unsigned int);
typedef int (*Comp)(const char *,char *,int,int *);
typedef int (*Commit)(const char *,char *,int);
typedef int (*Candidates)(const char *,char *,int,int *,int *,int *);
typedef void (*UpdateCtxFn)(const char *,const char *,const char *,const char *,ULONGLONG,const char *,const char *,ULONGLONG);
typedef void (*UploadModifyFn)(const char *,const char *,int);
typedef int (*GetStateFn)(const char *,int,int *);
static const char *endpoint="\\\\.\\pipe\\ObricIme\\oime-server";
static HANDLE input,output;
static char preedit[65536],candidates[65536],commit[65536],line[4096],number[256];
static char buf_a[2048],buf_b[1024],reason[64];
static char outbuf[262144],inbuf[4096];
static DWORD outlen=0,inpos=0,inlen=0;
static Down down;static Up up;static Comp getcomp;static Commit getcommit;static Candidates getcands;
static int selected,previous,next,cursor,candidate_size,input_state;
static void zero_mem(void *dst,DWORD n){unsigned char *p=(unsigned char *)dst;for(DWORD i=0;i<n;i++)p[i]=0;}
static void flush_out(void){
    DWORD off=0;
    while(off<outlen){
        DWORD n=0;
        if(!WriteFile(output,outbuf+off,outlen-off,&n,0)||!n)break;
        off+=n;
    }
    outlen=0;
}
static void append_bytes(const char *s,DWORD len){
    if(len>sizeof(outbuf)-outlen)flush_out();
    if(len>=sizeof(outbuf)){
        DWORD off=0;
        while(off<len){
            DWORD n=0;
            if(!WriteFile(output,s+off,len-off,&n,0)||!n)break;
            off+=n;
        }
        return;
    }
    for(DWORD i=0;i<len;i++)outbuf[outlen++]=s[i];
}
static void append_char(char c){if(outlen>=sizeof(outbuf))flush_out();outbuf[outlen++]=c;}
static void write_str(const char *s){append_bytes(s,(DWORD)lstrlenA(s));}
static void quoted(const char *s){
    append_char('"');
    for(int i=0;s[i];i++){
        unsigned char c=(unsigned char)s[i];
        if(c=='"'||c=='\\'){append_char('\\');append_char((char)c);}
        else if(c<32){char b[8];wsprintfA(b,"\\u%04x",c);append_bytes(b,6);}
        else append_char((char)c);
    }
    append_char('"');
}
static int read_line(char *dst,int cap){
    int length=0;
    for(;;){
        if(inpos>=inlen){
            DWORD n=0;
            if(!ReadFile(input,inbuf,sizeof(inbuf),&n,0)||!n)return 0;
            inpos=0;inlen=n;
        }
        char c=inbuf[inpos++];
        if(c=='\n')break;
        if(length<cap-1)dst[length++]=c;
    }
    if(length>0&&dst[length-1]=='\r')length--;
    dst[length]=0;
    return 1;
}
static unsigned parse(char **p){unsigned n=0;while(**p==' ')(*p)++;while(**p>='0'&&**p<='9'){n=n*10+**p-'0';(*p)++;}return n;}
static int hex_val(char c){
    if(c>='0'&&c<='9')return c-'0';
    if(c>='a'&&c<='f')return c-'a'+10;
    if(c>='A'&&c<='F')return c-'A'+10;
    return -1;
}
static int decode_hex(char **p,char *dst,int cap){
    while(**p==' ')(*p)++;
    if(**p=='-'&&((*p)[1]==' '||(*p)[1]==0)){(*p)++;dst[0]=0;return 0;}
    int len=0;
    while(**p&&**p!=' '){
        int hi=hex_val((*p)[0]),lo=hex_val((*p)[1]);
        if(hi<0||lo<0){while(**p&&**p!=' ')(*p)++;break;}
        if(len<cap-1)dst[len++]=(char)((hi<<4)|lo);
        (*p)+=2;
    }
    dst[len]=0;
    return len;
}
static void parse_word(char **p,char *dst,int cap){
    while(**p==' ')(*p)++;
    int len=0;
    while(**p&&**p!=' '){if(len<cap-1)dst[len++]=**p;(*p)++;}
    dst[len]=0;
}
static int key(unsigned vk){
    return down(endpoint,vk,GetTickCount64()*1000,"fcitx5-doubao.exe");
}
static void snapshot(void){
    preedit[0]=candidates[0]=commit[0]=0;cursor=selected=previous=next=0;
    getcomp(endpoint,preedit,sizeof(preedit),&cursor);
    candidate_size=getcands(endpoint,candidates,sizeof(candidates),&selected,&previous,&next);
    getcommit(endpoint,commit,sizeof(commit));
}
static int move_selection(unsigned target){
    snapshot();
    int attempts=0;
    while(selected!=(int)target&&attempts++<512){
        int old=selected;key(selected<(int)target?VK_DOWN:VK_UP);snapshot();
        if(selected==old)break;
    }
    return selected==(int)target?0:-2;
}
static void report(int result){
    wsprintfA(number,"{\"result\":%d,\"cursor\":%d,\"selected\":%d,\"has_prev\":%d,\"has_next\":%d,\"input_state\":%d,\"preedit\":",result,cursor,selected,previous,next,input_state);
    write_str(number);quoted(preedit);write_str(",\"candidates\":");quoted(candidates);write_str(",\"commit\":");quoted(commit);write_str("}\n");
    flush_out();
}
static int launch_service_direct(void){
    if(WaitNamedPipeA(endpoint,50))return 1;
    const wchar_t *exe=L"C:\\DoubaoIme\\versions\\v0.9.2.7\\ImeService.exe";
    const wchar_t *dir=L"C:\\DoubaoIme\\versions\\v0.9.2.7";
    wchar_t cmd[128];int n=lstrlenW(exe);cmd[0]=L'"';
    for(int i=0;i<n;i++)cmd[i+1]=exe[i];
    cmd[n+1]=L'"';cmd[n+2]=0;
    STARTUPINFOW si;PROCESS_INFORMATION pi;
    zero_mem(&si,sizeof(si));zero_mem(&pi,sizeof(pi));si.cb=sizeof(si);
    if(!CreateProcessW(exe,cmd,0,0,FALSE,DETACHED_PROCESS|CREATE_NO_WINDOW,0,dir,&si,&pi))return 0;
    CloseHandle(pi.hThread);CloseHandle(pi.hProcess);
    for(int i=0;i<100;i++){if(WaitNamedPipeA(endpoint,100))return 1;Sleep(100);}
    return 0;
}
static void shutdown_clean(One out,One deactivate){
    key(VK_ESCAPE);
    out(endpoint);
    if(deactivate)deactivate(endpoint);
    Sleep(150);
    ExitProcess(0);
}
void mainCRTStartup(void){
    input=GetStdHandle(STD_INPUT_HANDLE);output=GetStdHandle(STD_OUTPUT_HANDLE);
    SetErrorMode(SEM_FAILCRITICALERRORS|SEM_NOGPFAULTERRORBOX);
    HKEY hKey;const wchar_t *ver=L"C:\\DoubaoIme\\versions\\v0.9.2.7";
    DWORD cb=(lstrlenW(ver)+1)*sizeof(wchar_t);
    if(RegCreateKeyExW(HKEY_CURRENT_USER,L"SOFTWARE\\DoubaoIme",0,0,0,KEY_SET_VALUE,0,&hKey,0)==0){
        RegSetValueExW(hKey,L"VersionDir",0,REG_SZ,(const BYTE *)ver,cb);RegCloseKey(hKey);
    }
    if(RegCreateKeyExW(HKEY_LOCAL_MACHINE,L"SOFTWARE\\DoubaoIme",0,0,0,KEY_SET_VALUE,0,&hKey,0)==0){
        RegSetValueExW(hKey,L"VersionDir",0,REG_SZ,(const BYTE *)ver,cb);RegCloseKey(hKey);
    }
    SetCurrentDirectoryW(ver);SetDllDirectoryW(ver);
    HMODULE dll=LoadLibraryW(L"C:\\DoubaoIme\\versions\\v0.9.2.7\\rpc.dll");
    if(!dll)ExitProcess(2);
#define LOAD(type,var,name) type var=(type)GetProcAddress(dll,name);if(!var)ExitProcess(3)
    LOAD(Ensure,ensure,"RpcPipe_EnsureServerRunning");
    LOAD(Focus,focus,"RpcPipe_FocusIn");LOAD(One,out,"RpcPipe_FocusOut");
    LOAD(Show,show,"RpcPipe_SetUIElementShowState");
    down=(Down)GetProcAddress(dll,"RpcPipe_KeyDown");up=(Up)GetProcAddress(dll,"RpcPipe_KeyUp");
    getcomp=(Comp)GetProcAddress(dll,"RpcPipe_GetCompTextUtf8");getcommit=(Commit)GetProcAddress(dll,"RpcPipe_GetCommitTextUtf8");
    getcands=(Candidates)GetProcAddress(dll,"RpcPipe_GetCandidateListUtf8");
    if(!down||!up||!getcomp||!getcommit||!getcands)ExitProcess(3);
    UpdateCtxFn update_ctx=(UpdateCtxFn)GetProcAddress(dll,"RpcPipe_UpdateHostContextUtf8");
    UploadModifyFn upload_modify=(UploadModifyFn)GetProcAddress(dll,"RpcPipe_UploadModifyPair");
    GetStateFn get_state=(GetStateFn)GetProcAddress(dll,"RpcPipe_GetInputState");
    One deactivate=(One)GetProcAddress(dll,"RpcPipe_DeActivate");
    if(!launch_service_direct()){
        ensure();
        for(int i=0;i<150;i++){if(WaitNamedPipeA(endpoint,100))break;Sleep(100);}
    }
    focus(endpoint,"fcitx5-doubao");show(endpoint,0);key(VK_ESCAPE);snapshot();
    write_str("{\"ready\":true}\n");flush_out();
    for(;;){
        if(!read_line(line,sizeof(line)))shutdown_clean(out,deactivate);
        int result=0;char *p=line+1;int need_snapshot=1;
        if(line[0]=='F'){key(VK_ESCAPE);out(endpoint);focus(endpoint,"fcitx5-doubao");show(endpoint,0);}
        else if(line[0]=='R'){
            key(VK_ESCAPE);out(endpoint);
            preedit[0]=candidates[0]=commit[0]=0;cursor=selected=previous=next=0;need_snapshot=0;
        }else if(line[0]=='K'){unsigned vk=parse(&p),release=parse(&p);result=release?up(endpoint,vk):key(vk);}
        else if(line[0]=='S'){unsigned target=parse(&p);result=move_selection(target)==0?key(VK_SPACE):-2;}
        else if(line[0]=='M'){unsigned target=parse(&p);result=move_selection(target)==0?1:-2;}
        else if(line[0]=='C'){
            decode_hex(&p,buf_a,sizeof(buf_a));decode_hex(&p,buf_b,sizeof(buf_b));parse_word(&p,reason,sizeof(reason));
            if(update_ctx)update_ctx(endpoint,buf_a,buf_b,"",GetTickCount64(),reason[0]?reason:"sync","fcitx5-doubao.exe",0x1001ULL);
            preedit[0]=candidates[0]=commit[0]=0;cursor=selected=previous=next=0;need_snapshot=0;
        }else if(line[0]=='U'){
            int n=decode_hex(&p,buf_a,sizeof(buf_a));
            if(upload_modify&&n>0){upload_modify(endpoint,buf_a,n);result=1;}
            preedit[0]=candidates[0]=commit[0]=0;cursor=selected=previous=next=0;need_snapshot=0;
        }else if(line[0]=='P'){result=1;}
        else if(line[0]=='I'){
            input_state=0;
            if(get_state){for(int i=0;i<4;i++){int v=0;if(get_state(endpoint,i,&v)&&v)input_state|=(1<<i);}}
            preedit[0]=candidates[0]=commit[0]=0;cursor=selected=previous=next=0;need_snapshot=0;
        }else if(line[0]=='Q'){shutdown_clean(out,deactivate);}
        else{result=-3;commit[0]=0;need_snapshot=0;}
        if(need_snapshot)snapshot();
        report(result);
    }
}
