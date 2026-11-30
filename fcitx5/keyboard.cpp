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
#include <fcitx/userinterface.h>
#include <fcitx-utils/misc.h>
#include <fcitx-utils/standardpath.h>
#include <fcitx-utils/utf8.h>
#include <json-c/json.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <poll.h>
#include <unistd.h>
#include <cerrno>
#include <chrono>
#include <cstring>
#include <cstdlib>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <unordered_set>

struct Reply { int result=0, cursor=0, selected=0, hasNext=0; std::string preedit, commit; std::vector<std::string> candidates; };

static Reply request(const std::string &command) {
    const char *configured=std::getenv("DOUBAO_KEYBOARD_SOCKET"), *runtime=std::getenv("XDG_RUNTIME_DIR");
    if (!configured&&!runtime) throw std::runtime_error("Missing runtime directory");
    std::string path=configured?configured:std::string(runtime)+"/doubaoime-keyboard.sock";
    sockaddr_un address{}; address.sun_family=AF_UNIX;
    if(path.size()>=sizeof(address.sun_path))throw std::runtime_error("Socket path too long");
    std::memcpy(address.sun_path,path.c_str(),path.size()+1);
    int fd=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC|SOCK_NONBLOCK,0);
    if(fd<0)throw std::runtime_error("Cannot create socket");
    struct Close{int fd;~Close(){close(fd);}} closer{fd};
    auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(500);
    auto wait=[&](short events){
        auto left=std::chrono::duration_cast<std::chrono::milliseconds>(deadline-std::chrono::steady_clock::now()).count();
        pollfd p{fd,events,0};
        if(left<=0||poll(&p,1,int(left))<=0)throw std::runtime_error("Engine timeout");
    };
    if(connect(fd,reinterpret_cast<sockaddr*>(&address),sizeof(address))<0){
        if(errno!=EINPROGRESS)throw std::runtime_error("Engine unavailable");
        wait(POLLOUT);int error=0;socklen_t len=sizeof(error);getsockopt(fd,SOL_SOCKET,SO_ERROR,&error,&len);
        if(error)throw std::runtime_error("Engine unavailable");
    }
    std::string outgoing=command+"\n";size_t sent=0;
    while(sent<outgoing.size()){
        wait(POLLOUT);auto n=send(fd,outgoing.data()+sent,outgoing.size()-sent,MSG_NOSIGNAL);
        if(n<0&&errno==EAGAIN)continue;
        if(n<=0)throw std::runtime_error("Engine disconnected");
        sent+=size_t(n);
    }
    std::string data;char buffer[8192];
    while(data.find('\n')==std::string::npos){
        wait(POLLIN);auto n=recv(fd,buffer,sizeof(buffer),0);
        if(n<0&&errno==EAGAIN)continue;
        if(n<=0)throw std::runtime_error("Engine disconnected");
        data.append(buffer,size_t(n));if(data.size()>1000000)throw std::runtime_error("Response too large");
    }
    std::unique_ptr<json_object,decltype(&json_object_put)> object(json_tokener_parse(data.c_str()),json_object_put);
    if(!object)throw std::runtime_error("Invalid engine response");
    auto value=[&](const char *name){json_object *v=nullptr;json_object_object_get_ex(object.get(),name,&v);return v;};
    auto string=[&](const char *name){auto v=value(name);if(!v||!json_object_is_type(v,json_type_string))throw std::runtime_error("Invalid text");
        std::string s=json_object_get_string(v);if(!fcitx::utf8::validate(s))throw std::runtime_error("Invalid UTF-8");return s;};
    Reply r;r.result=json_object_get_int(value("result"));r.cursor=json_object_get_int(value("cursor"));r.selected=json_object_get_int(value("selected"));
    if(auto v=value("has_next"))r.hasNext=json_object_get_int(v);
    r.preedit=string("preedit");r.commit=string("commit");
    std::istringstream lines(string("candidates"));std::string candidate;
    while(std::getline(lines,candidate))if(!candidate.empty())r.candidates.push_back(candidate);
    if(r.result<0)throw std::runtime_error("Engine rejected request");
    return r;
}

class Engine;
class Word final:public fcitx::CandidateWord {
public:
    Word(Engine *engine,int index,unsigned generation,std::string text):CandidateWord(fcitx::Text(text)),engine_(engine),index_(index),generation_(generation){}
    void select(fcitx::InputContext *ic)const override;
private:Engine *engine_;int index_;unsigned generation_;
};

class Engine final:public fcitx::InputMethodEngine {
public:
    explicit Engine(fcitx::Instance *instance):instance_(instance){
        settingsAction_.setShortText("豆包设置");
        settingsAction_.setIcon("doubao-ime-linux");
        settingsAction_.registerAction("doubao-settings", &instance_->userInterfaceManager());
        settingsConnection_=settingsAction_.connect<fcitx::SimpleAction::Activated>([](fcitx::InputContext *){
            auto desktop=fcitx::StandardPath::global().locate(
                fcitx::StandardPath::Type::Data, "applications/doubao-settings.desktop");
            if(!desktop.empty())fcitx::startProcess({"gio", "launch", desktop});
        });
        if(!std::getenv("DOUBAO_KEYBOARD_SOCKET")){
            const char *runtime=std::getenv("XDG_RUNTIME_DIR");
            if(runtime){
                std::string path=std::string(runtime)+"/doubaoime-keyboard.sock";
                if(access(path.c_str(),F_OK)!=0)ensureBackendStarted();
            }
        }
    }
    void activate(const fcitx::InputMethodEntry &,fcitx::InputContextEvent &event)override {
        if(!fcitx::StandardPath::global().locate(fcitx::StandardPath::Type::Data,
                                               "applications/doubao-settings.desktop").empty()){
            event.inputContext()->statusArea().addAction(fcitx::StatusGroup::InputMethod, &settingsAction_);
            event.inputContext()->updateUserInterface(fcitx::UserInterfaceComponent::StatusArea);
        }
        target_=event.inputContext()->watch();
        if(sensitive(target_.get()))return;
        transact(event.inputContext(),"F");
    }
    void reset(const fcitx::InputMethodEntry &,fcitx::InputContextEvent &event)override {
        if(target_.get()==event.inputContext()){try{request("R");}catch(...){}target_.unwatch();}
        clear(event.inputContext());
    }
    void choose(fcitx::InputContext *ic,int index,unsigned generation){
        if(ic!=target_.get()||generation!=generation_||!ic->hasFocus()||sensitive(ic))return;
        transact(ic,"S "+std::to_string(index));
    }
    void keyEvent(const fcitx::InputMethodEntry &,fcitx::KeyEvent &event)override {
        auto keycode=event.rawKey().code();
        auto *ic=event.inputContext();
        if(sensitive(ic))return;

        // 1. Release 事件严格对称闭环处理：
        // 若此按键的按下事件（KeyDown）此前被输入法消费，则释放事件必须无条件由输入法消费闭环，
        // 绝不能漏放给客户端应用，防止客户端应用丢失 Release 从而陷入物理 Auto-Repeat 连击狂删。
        if(event.isRelease()){
            if(consumedKeys_.erase(keycode)){
                event.filterAndAccept();
                return;
            }
            // 若此按键此前未被消费（已放行给应用），则 Release 必须原样放行给应用
            return;
        }

        // 2. 修饰快捷键组合直通：
        if(event.key().states().testAny(fcitx::KeyStates(fcitx::KeyState::Ctrl)|fcitx::KeyState::Alt|fcitx::KeyState::Super|fcitx::KeyState::Super2)){
            if(!event.key().isModifier()&&target_.get()==ic){try{request("R");}catch(...){}clear(ic);target_.unwatch();}
            consumedKeys_.erase(keycode);
            return;
        }
        if(target_.get()!=ic){target_=ic->watch();transact(ic,"F");if(target_.get()!=ic)return;}

        auto sym=event.rawKey().sym();
        auto unicode=fcitx::Key::keySymToUnicode(sym);
        auto candidates=ic->inputPanel().candidateList();
        bool hasCandidates=candidates&&!candidates->empty();
        bool hasComp=hasCandidates||!currentPreedit_.empty();

        // 3. 候选词交互（有候选词列表时）：
        if(hasCandidates){
            int index=unicode>='1'&&unicode<='9'?int(unicode-'1'):-1;
            if(sym==FcitxKey_space)index=candidates->cursorIndex()<0?0:candidates->cursorIndex();
            if(index>=0&&index<candidates->size()){
                candidates->candidate(index).select(ic);
                consumedKeys_.insert(keycode);
                event.filterAndAccept();
                return;
            }
            bool noMod=!event.key().states().testAny(
                fcitx::KeyStates(fcitx::KeyState::Ctrl)|fcitx::KeyState::Alt|
                fcitx::KeyState::Super|fcitx::KeyState::Super2|fcitx::KeyState::Shift);
            bool isNextPage=event.key().checkKeyList(instance_->globalConfig().defaultNextPage())||
                (noMod&&(sym==FcitxKey_equal||sym==FcitxKey_period||
                         sym==FcitxKey_Page_Down||sym==FcitxKey_KP_Page_Down));
            bool isPrevPage=event.key().checkKeyList(instance_->globalConfig().defaultPrevPage())||
                (noMod&&(sym==FcitxKey_minus||sym==FcitxKey_comma||
                         sym==FcitxKey_Page_Up||sym==FcitxKey_KP_Page_Up));
            if(isNextPage||isPrevPage){
                if(auto *pages=candidates->toPageable()){
                    if(isNextPage){
                        if(hasMoreCandidates_&&pages->currentPage()+2>=pages->totalPages())
                            expandCandidates(candidates.get());
                        if(pages->hasNext())pages->next();
                    }else if(pages->hasPrev()){
                        pages->prev();
                    }
                    consumedKeys_.insert(keycode);
                    ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
                    event.filterAndAccept();
                    return;
                }
            }
            bool isNextCand=event.key().checkKeyList(instance_->globalConfig().defaultNextCandidate())||
                (noMod&&(sym==FcitxKey_Down||sym==FcitxKey_Right));
            bool isPrevCand=event.key().checkKeyList(instance_->globalConfig().defaultPrevCandidate())||
                (noMod&&(sym==FcitxKey_Up||sym==FcitxKey_Left));
            if(isNextCand||isPrevCand){
                if(auto *cursor=candidates->toCursorMovable()){
                    if(isNextCand){
                        auto *pages=candidates->toPageable();
                        if(hasMoreCandidates_&&pages&&pages->currentPage()+2>=pages->totalPages())
                            expandCandidates(candidates.get());
                        cursor->nextCandidate();
                    }else{
                        cursor->prevCandidate();
                    }
                    consumedKeys_.insert(keycode);
                    ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
                    event.filterAndAccept();
                    return;
                }
            }
        }

        // 4. 空闲状态保护门禁：
        // 当输入法处于空闲状态（无预编辑拼音且无候选词）时，编辑与光标导航键必须直接原生放行给应用，
        // 绝不走跨进程 Wine RPC。从根本上杜绝空闲退格时因跨进程超时或状态不一致导致的狂删与卡死。
        if(!hasComp){
            switch(sym){
            case FcitxKey_BackSpace:
            case FcitxKey_Delete:
            case FcitxKey_Return:
            case FcitxKey_KP_Enter:
            case FcitxKey_Tab:
            case FcitxKey_Escape:
            case FcitxKey_Left:
            case FcitxKey_Right:
            case FcitxKey_Up:
            case FcitxKey_Down:
            case FcitxKey_Home:
            case FcitxKey_End:
            case FcitxKey_Page_Up:
            case FcitxKey_Page_Down:
                consumedKeys_.erase(keycode);
                return;
            default:
                break;
            }
        }

        // 5. 将常规按键转为 vk 发送给 Wine 引擎：
        unsigned vk=symToVk(sym,event.rawKey());
        if(!vk){
            consumedKeys_.erase(keycode);
            return;
        }

        if(transact(ic,"K "+std::to_string(vk)+" 0")){
            consumedKeys_.insert(keycode);
            event.filterAndAccept();
        }else{
            consumedKeys_.erase(keycode);
        }
    }
private:
    friend class Word;
    static unsigned symToVk(fcitx::KeySym sym,const fcitx::Key &rawKey){
        auto unicode=fcitx::Key::keySymToUnicode(sym);
        unsigned vk=0;
        if(unicode>='a'&&unicode<='z')vk=unicode-'a'+'A';
        else if((unicode>='A'&&unicode<='Z')||(unicode>='0'&&unicode<='9')||unicode==' ')vk=unicode;
        else switch(sym){
        case FcitxKey_BackSpace:vk=8;break;case FcitxKey_Tab:vk=9;break;
        case FcitxKey_Return:case FcitxKey_KP_Enter:vk=13;break;
        case FcitxKey_Escape:vk=27;break;case FcitxKey_Left:vk=37;break;case FcitxKey_Right:vk=39;break;
        case FcitxKey_Home:vk=36;break;case FcitxKey_End:vk=35;break;case FcitxKey_Delete:vk=46;break;
        case FcitxKey_comma:case FcitxKey_less:vk=188;break;
        case FcitxKey_period:case FcitxKey_greater:vk=190;break;
        case FcitxKey_apostrophe:case FcitxKey_quotedbl:vk=222;break;
        case FcitxKey_semicolon:case FcitxKey_colon:vk=186;break;
        case FcitxKey_slash:case FcitxKey_question:vk=191;break;
        case FcitxKey_minus:case FcitxKey_underscore:vk=189;break;
        case FcitxKey_equal:case FcitxKey_plus:vk=187;break;
        case FcitxKey_bracketleft:case FcitxKey_braceleft:vk=219;break;
        case FcitxKey_bracketright:case FcitxKey_braceright:vk=221;break;
        case FcitxKey_backslash:case FcitxKey_bar:vk=220;break;
        case FcitxKey_grave:case FcitxKey_asciitilde:vk=192;break;
        case FcitxKey_exclam:vk='1';break;case FcitxKey_at:vk='2';break;
        case FcitxKey_numbersign:vk='3';break;case FcitxKey_dollar:vk='4';break;
        case FcitxKey_percent:vk='5';break;case FcitxKey_asciicircum:vk='6';break;
        case FcitxKey_ampersand:vk='7';break;case FcitxKey_asterisk:vk='8';break;
        case FcitxKey_parenleft:vk='9';break;case FcitxKey_parenright:vk='0';break;
        default:return 0;
        }
        if(rawKey.states().test(fcitx::KeyState::Shift))vk|=0x1000;
        if(rawKey.states().test(fcitx::KeyState::CapsLock))vk|=0x2000;
        return vk;
    }
    static bool sensitive(fcitx::InputContext *ic){return !ic||ic->capabilityFlags().testAny(fcitx::CapabilityFlag::PasswordOrSensitive);}
    void clear(fcitx::InputContext *ic){
        generation_++;
        hasMoreCandidates_=false;
        currentPreedit_.clear();
        consumedKeys_.clear();
        ic->inputPanel().reset();
        ic->updatePreedit();
        ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
    }
    void expandCandidates(fcitx::CandidateList *candidates){
        auto *mod=candidates?candidates->toModifiable():nullptr;
        if(!mod||!hasMoreCandidates_)return;
        int existing=mod->totalSize();
        if(existing<=0)return;
        try{
            auto reply=request("M "+std::to_string(existing));
            for(size_t i=size_t(existing);i<reply.candidates.size();i++)
                mod->append(std::make_unique<Word>(this,int(i),generation_,reply.candidates[i]));
            hasMoreCandidates_=reply.hasNext!=0&&int(reply.candidates.size())>existing;
        }catch(const std::exception &){
            hasMoreCandidates_=false;
        }
    }
    bool transact(fcitx::InputContext *ic,const std::string &command){
        try{
            auto reply=request(command);generation_++;
            hasMoreCandidates_=reply.hasNext!=0;
            currentPreedit_=reply.preedit;
            auto &panel=ic->inputPanel();panel.reset();
            if(!reply.commit.empty()&&ic->hasFocus())ic->commitString(reply.commit);
            fcitx::Text preedit(reply.preedit,fcitx::TextFormatFlags(fcitx::TextFormatFlag::Underline)|fcitx::TextFormatFlag::DontCommit);
            preedit.setCursor(std::max(0,std::min(reply.cursor,int(reply.preedit.size()))));
            panel.setClientPreedit(preedit);
            if(!ic->capabilityFlags().test(fcitx::CapabilityFlag::Preedit))
                panel.setPreedit(preedit);
            if(!reply.candidates.empty()){
                auto list=std::make_unique<fcitx::CommonCandidateList>();list->setPageSize(9);
                list->setLabels({"1","2","3","4","5","6","7","8","9"});
                list->setCursorPositionAfterPaging(fcitx::CursorPositionAfterPaging::ResetToFirst);
                for(size_t i=0;i<reply.candidates.size();i++)list->append(std::make_unique<Word>(this,int(i),generation_,reply.candidates[i]));
                list->setGlobalCursorIndex(std::max(0,std::min(reply.selected,int(reply.candidates.size())-1)));
                panel.setCandidateList(std::move(list));
            }
            ic->updatePreedit();ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
            return reply.result>0;
        }catch(const std::exception &){
            clear(ic);target_.unwatch();
            ensureBackendStarted();
            if(command!="F"){
                ic->inputPanel().setAuxUp(fcitx::Text("豆包引擎启动中，请稍候..."));
                ic->updateUserInterface(fcitx::UserInterfaceComponent::InputPanel);
            }
            return false;
        }
    }
    void ensureBackendStarted(){
        if(std::getenv("DOUBAO_KEYBOARD_SOCKET"))return;
        auto now=std::chrono::steady_clock::now();
        if(now-lastStartAttempt_<std::chrono::seconds(5))return;
        lastStartAttempt_=now;
        fcitx::startProcess({"systemctl","--user","start","doubao-keyboard.service"});
    }
    fcitx::Instance *instance_;
    fcitx::SimpleAction settingsAction_;
    fcitx::ScopedConnection settingsConnection_;
    fcitx::TrackableObjectReference<fcitx::InputContext> target_;
    unsigned generation_=0;
    bool hasMoreCandidates_=false;
    std::unordered_set<unsigned> consumedKeys_;
    std::string currentPreedit_;
    std::chrono::steady_clock::time_point lastStartAttempt_{};
};
void Word::select(fcitx::InputContext *ic)const{engine_->choose(ic,index_,generation_);}
class Factory:public fcitx::AddonFactory{public:fcitx::AddonInstance *create(fcitx::AddonManager *m)override{return new Engine(m->instance());}};
FCITX_ADDON_FACTORY(Factory);
