#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>
#include <fcitx/action.h>
#include <fcitx/candidatelist.h>
#include <fcitx/globalconfig.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>
#include <fcitx/statusarea.h>
#include <fcitx/surroundingtext.h>
#include <fcitx/userinterface.h>
#include <fcitx-utils/event.h>
#include <fcitx-utils/misc.h>
#include <fcitx-utils/standardpath.h>
#include <fcitx-utils/utf8.h>
#include <json-c/json.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <poll.h>
#include <unistd.h>
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <memory>
#include <stdexcept>
#include <unordered_set>

struct Reply { int result=0, cursor=0, selected=0, hasNext=0; std::string preedit, commit; std::vector<std::string> candidates; };

class BrokerClient {
public:
    ~BrokerClient(){closeSocket();}
    bool connected()const{return fd_>=0;}
    Reply request(const std::string &command){
        const char *cfg=std::getenv("DOUBAO_KEYBOARD_SOCKET"), *rt=std::getenv("XDG_RUNTIME_DIR");
        if(!cfg&&!rt)throw std::runtime_error("Missing runtime directory");
        std::string path=cfg?cfg:std::string(rt)+"/doubaoime-keyboard.sock";
        if(fd_>=0&&path!=sockPath_)closeSocket();
        for(int attempt=0;attempt<2;attempt++){
            bool reused=false;
            if(fd_>=0){
                pollfd chk{fd_,POLLIN|POLLERR|POLLHUP,0};
                if(poll(&chk,1,0)>0&&(chk.revents&(POLLERR|POLLHUP|POLLNVAL)))closeSocket(); else reused=true;
            }
            if(fd_<0)connectSocket(path);
            try{return exchange(command);}
            catch(const DisconnectError &){closeSocket();if(reused&&attempt==0)continue;throw std::runtime_error("Engine disconnected");}
            catch(...){closeSocket();throw;}
        }
        throw std::runtime_error("Engine disconnected");
    }
private:
    struct DisconnectError : std::runtime_error { using std::runtime_error::runtime_error; };
    using Clock=std::chrono::steady_clock;
    void closeSocket(){if(fd_>=0){close(fd_);fd_=-1;}rxBuf_.clear();}
    static void waitFd(int fd,short ev,Clock::time_point dl,bool disc){
        for(;;){
            auto left=std::chrono::duration_cast<std::chrono::milliseconds>(dl-Clock::now()).count();
            if(left<=0)throw std::runtime_error("Engine timeout");
            pollfd p{fd,ev,0}; int rc=poll(&p,1,int(left));
            if(rc<0&&errno==EINTR)continue;
            if(rc<=0)throw std::runtime_error("Engine timeout");
            if(disc&&(p.revents&(POLLERR|POLLNVAL)))throw DisconnectError("Engine disconnected");
            return;
        }
    }
    void connectSocket(const std::string &path){
        sockaddr_un addr{}; addr.sun_family=AF_UNIX;
        if(path.size()>=sizeof(addr.sun_path))throw std::runtime_error("Socket path too long");
        std::memcpy(addr.sun_path,path.c_str(),path.size()+1);
        int fd=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
        if(fd<0)throw std::runtime_error("Cannot create socket");
        if(connect(fd,reinterpret_cast<sockaddr*>(&addr),sizeof(addr))<0){
            if(errno!=EINPROGRESS){close(fd);throw std::runtime_error("Engine unavailable");}
            try{waitFd(fd,POLLOUT,Clock::now()+std::chrono::milliseconds(500),false);}catch(...){close(fd);throw;}
            int err=0; socklen_t len=sizeof(err); getsockopt(fd,SOL_SOCKET,SO_ERROR,&err,&len);
            if(err){close(fd);throw std::runtime_error("Engine unavailable");}
        }
        fd_=fd; sockPath_=path; rxBuf_.clear();
    }
    Reply exchange(const std::string &command){
        auto dl=Clock::now()+std::chrono::milliseconds(500);
        std::string out=command+"\n"; size_t sent=0;
        while(sent<out.size()){
            waitFd(fd_,POLLOUT,dl,true);
            auto n=send(fd_,out.data()+sent,out.size()-sent,MSG_NOSIGNAL);
            if(n<0&&(errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR))continue;
            if(n<=0)throw DisconnectError("Engine disconnected");
            sent+=size_t(n);
        }
        char buf[8192]; size_t nl=std::string::npos;
        while((nl=rxBuf_.find('\n'))==std::string::npos){
            waitFd(fd_,POLLIN,dl,true);
            auto n=recv(fd_,buf,sizeof(buf),0);
            if(n<0&&(errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR))continue;
            if(n<=0)throw DisconnectError("Engine disconnected");
            rxBuf_.append(buf,size_t(n));
            if(rxBuf_.size()>1000000)throw std::runtime_error("Response too large");
        }
        std::string data=rxBuf_.substr(0,nl); rxBuf_.erase(0,nl+1);
        std::unique_ptr<json_object,decltype(&json_object_put)> obj(json_tokener_parse(data.c_str()),json_object_put);
        if(!obj)throw std::runtime_error("Invalid engine response");
        auto val=[&](const char *k){json_object *v=nullptr;json_object_object_get_ex(obj.get(),k,&v);return v;};
        auto str=[&](const char *k){auto v=val(k);if(!v||!json_object_is_type(v,json_type_string))throw std::runtime_error("Invalid text");
            std::string s=json_object_get_string(v);if(!fcitx::utf8::validate(s))throw std::runtime_error("Invalid UTF-8");return s;};
        Reply r; r.result=json_object_get_int(val("result")); r.cursor=json_object_get_int(val("cursor")); r.selected=json_object_get_int(val("selected"));
        if(auto v=val("has_next"))r.hasNext=json_object_get_int(v);
        r.preedit=str("preedit"); r.commit=str("commit");
        std::string cs=str("candidates");
        for(size_t i=0,j;i<cs.size();i=j+1){
            j=cs.find('\n',i); if(j==std::string::npos)j=cs.size();
            if(j>i)r.candidates.push_back(cs.substr(i,j-i));
            if(j==cs.size())break;
        }
        if(r.result<0)throw std::runtime_error("Engine rejected request");
        return r;
    }
    int fd_=-1; std::string sockPath_, rxBuf_;
};

class Engine;
class Word final:public fcitx::CandidateWord {
public:
    Word(Engine *e,int idx,unsigned gen,std::string t):CandidateWord(fcitx::Text(t)),engine_(e),index_(idx),generation_(gen){}
    void select(fcitx::InputContext *ic)const override;
private: Engine *engine_; int index_; unsigned generation_;
};

class Engine final:public fcitx::InputMethodEngine {
public:
    explicit Engine(fcitx::Instance *instance):instance_(instance){
        settingsAction_.setShortText("豆包设置"); settingsAction_.setIcon("doubao-ime-linux");
        settingsAction_.registerAction("doubao-settings",&instance_->userInterfaceManager());
        settingsConnection_=settingsAction_.connect<fcitx::SimpleAction::Activated>([](fcitx::InputContext *){
            auto d=fcitx::StandardPath::global().locate(fcitx::StandardPath::Type::Data,"applications/doubao-settings.desktop");
            if(!d.empty())fcitx::startProcess({"gio","launch",d});
        });
        if(!std::getenv("DOUBAO_KEYBOARD_SOCKET"))
            if(const char *rt=std::getenv("XDG_RUNTIME_DIR"))
                if(access((std::string(rt)+"/doubaoime-keyboard.sock").c_str(),F_OK)!=0)ensureBackendStarted();
    }
    void activate(const fcitx::InputMethodEntry &,fcitx::InputContextEvent &event)override {
        if(!fcitx::StandardPath::global().locate(fcitx::StandardPath::Type::Data,"applications/doubao-settings.desktop").empty()){
            event.inputContext()->statusArea().addAction(fcitx::StatusGroup::InputMethod,&settingsAction_);
            event.inputContext()->updateUserInterface(fcitx::UserInterfaceComponent::StatusArea);
        }
        target_=event.inputContext()->watch();
        if(sensitive(target_.get()))return;
        transact(event.inputContext(),"F"); sendContext(event.inputContext(),"focus_in");
    }
    void reset(const fcitx::InputMethodEntry &,fcitx::InputContextEvent &event)override {
        cancelRefresh(); auto *ic=event.inputContext();
        bool isTarget=(target_.get()==ic||target_.get()==nullptr);
        if(!hasActiveComposition_&&currentPreedit_.empty()){consumedKeys_.clear();if(hasErrorBanner_&&isTarget)clear(ic);return;}
        if(isTarget){if(target_.get()==ic){try{client_.request("R");}catch(...){}target_.unwatch();}clear(ic);}
        else consumedKeys_.clear();
    }
    void choose(fcitx::InputContext *ic,int index,unsigned generation){
        if(ic!=target_.get()||generation!=generation_||!ic->hasFocus()||sensitive(ic))return;
        transact(ic,"S "+std::to_string(index));
    }
    void keyEvent(const fcitx::InputMethodEntry &,fcitx::KeyEvent &event)override {
        auto keycode=event.rawKey().code(); auto *ic=event.inputContext();
        if(sensitive(ic))return;
        if(event.isRelease()){if(consumedKeys_.erase(keycode))event.filterAndAccept();return;}
        cancelRefresh();
        auto st=event.key().states();
        auto rawSt=event.rawKey().states();
        auto cands=ic->inputPanel().candidateList();
        bool hasCands=hasActiveComposition_&&cands&&!cands->empty();
        // Ctrl+Shift+1..9 demotes candidate at global index immediately.
        // Note: event.key().normalize() strips Shift from Control+Shift+!, so check rawSt too.
        if(hasCands&&st.test(fcitx::KeyState::Ctrl)&&(st.test(fcitx::KeyState::Shift)||rawSt.test(fcitx::KeyState::Shift))&&
           !st.testAny(fcitx::KeyStates(fcitx::KeyState::Alt)|fcitx::KeyState::Super|fcitx::KeyState::Super2)){
            int d=digitKey(event.rawKey().sym()); if(d<0)d=digitKey(event.key().sym());
            if(d>=0&&d<cands->size()){
                int off=cands->toPageable()?cands->toPageable()->currentPage()*9:0;
                transact(ic,"D "+std::to_string(off+d)); consumedKeys_.insert(keycode); event.filterAndAccept(); return;
            }
        }
        if(st.testAny(fcitx::KeyStates(fcitx::KeyState::Ctrl)|fcitx::KeyState::Alt|fcitx::KeyState::Super|fcitx::KeyState::Super2)){
            if(!event.key().isModifier()&&target_.get()==ic&&(hasActiveComposition_||!currentPreedit_.empty())){
                try{client_.request("R");}catch(...){}clear(ic);target_.unwatch();
            }
            consumedKeys_.erase(keycode); return;
        }
        if(target_.get()!=ic){target_=ic->watch();transact(ic,"F");if(target_.get()!=ic)return;sendContext(ic,"focus_in");}
        auto sym=event.rawKey().sym(); auto uni=fcitx::Key::keySymToUnicode(sym);
        cands=ic->inputPanel().candidateList(); hasCands=hasActiveComposition_&&cands&&!cands->empty();
        bool hasComp=hasCands||!currentPreedit_.empty();
        if(hasCands){
            int idx=(uni>='1'&&uni<='9')?int(uni-'1'):-1;
            if(sym==FcitxKey_space)idx=cands->cursorIndex()<0?0:cands->cursorIndex();
            if(idx>=0&&idx<cands->size()){cands->candidate(idx).select(ic);consumedKeys_.insert(keycode);event.filterAndAccept();return;}
            bool noMod=!st.testAny(fcitx::KeyStates(fcitx::KeyState::Ctrl)|fcitx::KeyState::Alt|fcitx::KeyState::Super|fcitx::KeyState::Super2|fcitx::KeyState::Shift);
            bool nextPg=event.key().checkKeyList(instance_->globalConfig().defaultNextPage())||(noMod&&(sym==FcitxKey_equal||sym==FcitxKey_period||sym==FcitxKey_Page_Down||sym==FcitxKey_KP_Page_Down));
            bool prevPg=event.key().checkKeyList(instance_->globalConfig().defaultPrevPage())||(noMod&&(sym==FcitxKey_minus||sym==FcitxKey_comma||sym==FcitxKey_Page_Up||sym==FcitxKey_KP_Page_Up));
            if((nextPg||prevPg)&&cands->toPageable()){
                auto *pg=cands->toPageable();
                if(nextPg){if(hasMoreCandidates_&&pg->currentPage()+2>=pg->totalPages())expandCandidates(cands.get());if(pg->hasNext())pg->next();}
                else if(pg->hasPrev())pg->prev();
                consumedKeys_.insert(keycode); ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel); event.filterAndAccept(); return;
            }
            bool nextC=event.key().checkKeyList(instance_->globalConfig().defaultNextCandidate())||(noMod&&(sym==FcitxKey_Down||sym==FcitxKey_Right));
            bool prevC=event.key().checkKeyList(instance_->globalConfig().defaultPrevCandidate())||(noMod&&(sym==FcitxKey_Up||sym==FcitxKey_Left));
            if((nextC||prevC)&&cands->toCursorMovable()){
                auto *cur=cands->toCursorMovable();
                if(nextC){auto *pg=cands->toPageable();if(hasMoreCandidates_&&pg&&pg->currentPage()+2>=pg->totalPages())expandCandidates(cands.get());cur->nextCandidate();}
                else cur->prevCandidate();
                consumedKeys_.insert(keycode); ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel); event.filterAndAccept(); return;
            }
        }
        // Idle-state protection: pass edit/navigation keys straight to app.
        if(!hasComp){
            if(sym==FcitxKey_BackSpace){
                popUtf8Char(recentCommitted_);
                if(client_.connected()&&!event.rawKey().states().test(fcitx::KeyState::Repeat)&&
                   (std::chrono::steady_clock::now()-lastCommitTime_)<=std::chrono::seconds(8))sendContext(ic,"backspace");
                consumedKeys_.erase(keycode); return;
            }
            static const fcitx::KeySym idle[]={FcitxKey_Delete,FcitxKey_Return,FcitxKey_KP_Enter,FcitxKey_Tab,FcitxKey_Escape,
                FcitxKey_Left,FcitxKey_Right,FcitxKey_Up,FcitxKey_Down,FcitxKey_Home,FcitxKey_End,FcitxKey_Page_Up,FcitxKey_Page_Down};
            if(std::find(std::begin(idle),std::end(idle),sym)!=std::end(idle)){consumedKeys_.erase(keycode);return;}
        }
        unsigned vk=symToVk(sym,event.rawKey());
        if(!vk){consumedKeys_.erase(keycode);return;}
        if(!hasComp)sendContext(ic,"key_down_sync");
        if(transact(ic,"K "+std::to_string(vk)+" 0")){consumedKeys_.insert(keycode);event.filterAndAccept();}
        else consumedKeys_.erase(keycode);
    }
private:
    friend class Word;
    static int digitKey(fcitx::KeySym sym){
        auto u=fcitx::Key::keySymToUnicode(sym);
        if(u>='1'&&u<='9')return int(u-'1');
        static const fcitx::KeySym sh[]={FcitxKey_exclam,FcitxKey_at,FcitxKey_numbersign,FcitxKey_dollar,FcitxKey_percent,
            FcitxKey_asciicircum,FcitxKey_ampersand,FcitxKey_asterisk,FcitxKey_parenleft};
        for(int i=0;i<9;i++)if(sh[i]==sym)return i;
        return -1;
    }
    static std::string utf8Tail(const std::string &s,size_t maxC){
        size_t n=0,pos=s.size(); while(pos>0&&n<maxC)if(((unsigned char)s[--pos]&0xc0)!=0x80)n++;
        return s.substr(pos);
    }
    static size_t utf8BytePos(const std::string &s,unsigned idx){
        size_t pos=0; for(unsigned c=0;pos<s.size()&&c<idx;c++){pos++;while(pos<s.size()&&((unsigned char)s[pos]&0xc0)==0x80)pos++;}
        return pos;
    }
    static void popUtf8Char(std::string &s){while(!s.empty()&&((unsigned char)s.back()&0xc0)==0x80)s.pop_back();if(!s.empty())s.pop_back();}
    static std::string toHex(const std::string &s){
        if(s.empty())return "-";
        static const char hex[]="0123456789abcdef"; std::string out; out.reserve(s.size()*2);
        for(unsigned char c:s){out.push_back(hex[c>>4]);out.push_back(hex[c&15]);}
        return out;
    }
    void sendContext(fcitx::InputContext *ic,const char *reason){
        std::string before,after;
        if(ic&&ic->capabilityFlags().test(fcitx::CapabilityFlag::SurroundingText)&&ic->surroundingText().isValid()){
            const auto &st=ic->surroundingText(); const auto &t=st.text();
            size_t pos=utf8BytePos(t,st.cursor());
            before=utf8Tail(t.substr(0,pos),24);
            std::string tail=t.substr(pos); after=tail.substr(0,utf8BytePos(tail,16));
            if(std::strcmp(reason,"backspace")==0)popUtf8Char(before);
        }else before=recentCommitted_;
        try{client_.request("C "+toHex(before)+" "+toHex(after)+" "+reason);}catch(...){}
    }
    static unsigned symToVk(fcitx::KeySym sym,const fcitx::Key &rawKey){
        auto u=fcitx::Key::keySymToUnicode(sym); unsigned vk=0;
        if(u>='a'&&u<='z')vk=u-'a'+'A';
        else if((u>='A'&&u<='Z')||(u>='0'&&u<='9')||u==' ')vk=u;
        else{
            static const std::pair<fcitx::KeySym,unsigned> tbl[]={
                {FcitxKey_BackSpace,8},{FcitxKey_Tab,9},{FcitxKey_Return,13},{FcitxKey_KP_Enter,13},{FcitxKey_Escape,27},
                {FcitxKey_End,35},{FcitxKey_Home,36},{FcitxKey_Left,37},{FcitxKey_Right,39},{FcitxKey_Delete,46},
                {FcitxKey_semicolon,186},{FcitxKey_colon,186},{FcitxKey_equal,187},{FcitxKey_plus,187},
                {FcitxKey_comma,188},{FcitxKey_less,188},{FcitxKey_minus,189},{FcitxKey_underscore,189},
                {FcitxKey_period,190},{FcitxKey_greater,190},{FcitxKey_slash,191},{FcitxKey_question,191},
                {FcitxKey_grave,192},{FcitxKey_asciitilde,192},{FcitxKey_bracketleft,219},{FcitxKey_braceleft,219},
                {FcitxKey_backslash,220},{FcitxKey_bar,220},{FcitxKey_bracketright,221},{FcitxKey_braceright,221},
                {FcitxKey_apostrophe,222},{FcitxKey_quotedbl,222},{FcitxKey_exclam,'1'},{FcitxKey_at,'2'},
                {FcitxKey_numbersign,'3'},{FcitxKey_dollar,'4'},{FcitxKey_percent,'5'},{FcitxKey_asciicircum,'6'},
                {FcitxKey_ampersand,'7'},{FcitxKey_asterisk,'8'},{FcitxKey_parenleft,'9'},{FcitxKey_parenright,'0'}};
            for(auto &kv:tbl)if(kv.first==sym){vk=kv.second;break;}
            if(!vk)return 0;
        }
        if(rawKey.states().test(fcitx::KeyState::Shift))vk|=0x1000;
        if(rawKey.states().test(fcitx::KeyState::CapsLock))vk|=0x2000;
        return vk;
    }
    static bool sensitive(fcitx::InputContext *ic){return !ic||ic->capabilityFlags().testAny(fcitx::CapabilityFlag::PasswordOrSensitive);}
    void cancelRefresh(){refreshTimer_.reset();}
    void armRefresh(){
        cancelRefresh(); if(!hasActiveComposition_)return;
        refreshTimer_=instance_->eventLoop().addTimeEvent(CLOCK_MONOTONIC,fcitx::now(CLOCK_MONOTONIC)+140000ULL,10000ULL,
            [this](fcitx::EventSourceTime *s,uint64_t){s->setEnabled(false);pollCloudRefresh();return true;});
    }
    void pollCloudRefresh(){
        auto *ic=target_.get(); if(!ic||!hasActiveComposition_||!ic->hasFocus()||sensitive(ic))return;
        unsigned gen=generation_;
        try{
            auto r=client_.request("P"); r.commit.clear();
            if(generation_==gen&&hasActiveComposition_&&!r.candidates.empty()&&(r.candidates!=lastCandidates_||r.preedit!=currentPreedit_)){generation_++;applyPanel(ic,r);}
        }catch(...){}
    }
    void clear(fcitx::InputContext *ic){
        cancelRefresh(); generation_++; hasActiveComposition_=hasErrorBanner_=hasMoreCandidates_=false;
        currentPreedit_.clear(); lastCandidates_.clear(); consumedKeys_.clear();
        ic->inputPanel().reset(); ic->updatePreedit(); ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
    }
    void expandCandidates(fcitx::CandidateList *candidates){
        auto *mod=candidates?candidates->toModifiable():nullptr;
        if(!mod||!hasMoreCandidates_)return;
        int existing=mod->totalSize(); if(existing<=0)return;
        try{
            auto reply=client_.request("M "+std::to_string(existing));
            for(size_t i=size_t(existing);i<reply.candidates.size();i++)mod->append(std::make_unique<Word>(this,int(i),generation_,reply.candidates[i]));
            lastCandidates_=reply.candidates; hasMoreCandidates_=reply.hasNext!=0&&int(reply.candidates.size())>existing;
        }catch(const std::exception &){hasMoreCandidates_=false;}
    }
    void applyPanel(fcitx::InputContext *ic,const Reply &reply){
        hasMoreCandidates_=reply.hasNext!=0; currentPreedit_=reply.preedit;
        hasActiveComposition_=!reply.preedit.empty()||!reply.candidates.empty(); hasErrorBanner_=false; lastCandidates_=reply.candidates;
        auto &panel=ic->inputPanel(); panel.reset();
        if(!reply.commit.empty()&&ic->hasFocus()){
            ic->commitString(reply.commit); recentCommitted_=utf8Tail(recentCommitted_+reply.commit,24);
            lastCommitTime_=std::chrono::steady_clock::now();
        }
        fcitx::Text preedit(reply.preedit,fcitx::TextFormatFlags(fcitx::TextFormatFlag::Underline)|fcitx::TextFormatFlag::DontCommit);
        preedit.setCursor(std::max(0,std::min(reply.cursor,int(reply.preedit.size()))));
        panel.setClientPreedit(preedit);
        if(!ic->capabilityFlags().test(fcitx::CapabilityFlag::Preedit))panel.setPreedit(preedit);
        if(!reply.candidates.empty()){
            auto list=std::make_unique<fcitx::CommonCandidateList>(); list->setPageSize(9); list->setLabels({"1","2","3","4","5","6","7","8","9"});
            list->setCursorPositionAfterPaging(fcitx::CursorPositionAfterPaging::ResetToFirst);
            for(size_t i=0;i<reply.candidates.size();i++)list->append(std::make_unique<Word>(this,int(i),generation_,reply.candidates[i]));
            list->setGlobalCursorIndex(std::max(0,std::min(reply.selected,int(reply.candidates.size())-1)));
            panel.setCandidateList(std::move(list));
        }
        ic->updatePreedit(); ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
    }
    bool transact(fcitx::InputContext *ic,const std::string &command){
        cancelRefresh(); bool hadActive=hasActiveComposition_||!currentPreedit_.empty();
        try{
            auto reply=client_.request(command); generation_++;
            bool nowActive=!reply.preedit.empty()||!reply.candidates.empty();
            if(command=="F"&&!hadActive&&reply.commit.empty()&&!nowActive){
                hasMoreCandidates_=hasActiveComposition_=hasErrorBanner_=false; currentPreedit_.clear(); lastCandidates_.clear(); return reply.result>0;
            }
            applyPanel(ic,reply);
            if(hasActiveComposition_&&!command.empty()&&command[0]!='F'&&command[0]!='P')armRefresh();
            return reply.result>0;
        }catch(const std::exception &){
            if(hadActive)clear(ic); else{hasActiveComposition_=hasMoreCandidates_=false;currentPreedit_.clear();lastCandidates_.clear();consumedKeys_.clear();}
            target_.unwatch(); ensureBackendStarted();
            if(command!="F"){hasErrorBanner_=true;ic->inputPanel().setAuxUp(fcitx::Text("豆包引擎启动中，请稍候..."));ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);}
            return false;
        }
    }
    void ensureBackendStarted(){
        if(std::getenv("DOUBAO_KEYBOARD_SOCKET"))return;
        auto now=std::chrono::steady_clock::now();
        if(now-lastStartAttempt_<std::chrono::seconds(5))return;
        lastStartAttempt_=now; fcitx::startProcess({"systemctl","--user","start","doubao-keyboard.service"});
    }
    fcitx::Instance *instance_; fcitx::SimpleAction settingsAction_; fcitx::ScopedConnection settingsConnection_;
    fcitx::TrackableObjectReference<fcitx::InputContext> target_; BrokerClient client_;
    std::unique_ptr<fcitx::EventSourceTime> refreshTimer_;
    unsigned generation_=0; bool hasActiveComposition_=false, hasErrorBanner_=false, hasMoreCandidates_=false;
    std::unordered_set<unsigned> consumedKeys_; std::string currentPreedit_, recentCommitted_;
    std::vector<std::string> lastCandidates_; std::chrono::steady_clock::time_point lastStartAttempt_{}, lastCommitTime_{};
};
void Word::select(fcitx::InputContext *ic)const{engine_->choose(ic,index_,generation_);}
class Factory:public fcitx::AddonFactory{public:fcitx::AddonInstance *create(fcitx::AddonManager *m)override{return new Engine(m->instance());}};
FCITX_ADDON_FACTORY(Factory);
