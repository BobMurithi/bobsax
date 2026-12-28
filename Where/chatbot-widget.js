(function() {
    const chatbotHTML = `
    <style>
        .chatbot-toggle {
            position: fixed;
            bottom: 20px;
            right: 20px;
            width: 60px;
            height: 60px;
            border-radius: 50%;
            background: linear-gradient(135deg, #00C6FF, #0072ff);
            border: none;
            cursor: pointer;
            box-shadow: 0 4px 20px rgba(0, 198, 255, 0.5);
            z-index: 9998;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: transform 0.3s, box-shadow 0.3s;
        }
        .chatbot-toggle:hover {
            transform: scale(1.1);
            box-shadow: 0 6px 25px rgba(0, 198, 255, 0.7);
        }
        .chatbot-toggle svg {
            width: 28px;
            height: 28px;
            fill: white;
        }
        .chatbot-container {
            position: fixed;
            bottom: 90px;
            right: 20px;
            width: 350px;
            max-width: calc(100vw - 40px);
            height: 500px;
            max-height: calc(100vh - 120px);
            background: linear-gradient(180deg, #0f2027 0%, #203a43 50%, #2c5364 100%);
            border-radius: 16px;
            box-shadow: 0 10px 40px rgba(0, 0, 0, 0.5);
            z-index: 9999;
            display: none;
            flex-direction: column;
            overflow: hidden;
            border: 1px solid rgba(0, 198, 255, 0.3);
        }
        .chatbot-container.open {
            display: flex;
        }
        .chatbot-header {
            background: linear-gradient(90deg, #00C6FF, #0072ff);
            padding: 15px 20px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .chatbot-header h3 {
            margin: 0;
            color: white;
            font-size: 16px;
            font-weight: 600;
        }
        .chatbot-header-info {
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .chatbot-avatar {
            width: 35px;
            height: 35px;
            background: rgba(255,255,255,0.2);
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 18px;
        }
        .chatbot-close {
            background: none;
            border: none;
            color: white;
            cursor: pointer;
            font-size: 24px;
            padding: 0;
            line-height: 1;
            opacity: 0.8;
        }
        .chatbot-close:hover {
            opacity: 1;
        }
        .chatbot-messages {
            flex: 1;
            overflow-y: auto;
            padding: 15px;
            display: flex;
            flex-direction: column;
            gap: 12px;
        }
        .chat-message {
            max-width: 85%;
            padding: 12px 16px;
            border-radius: 16px;
            font-size: 14px;
            line-height: 1.5;
            animation: messageSlide 0.3s ease;
        }
        @keyframes messageSlide {
            from { opacity: 0; transform: translateY(10px); }
            to { opacity: 1; transform: translateY(0); }
        }
        .chat-message.user {
            align-self: flex-end;
            background: linear-gradient(135deg, #00C6FF, #0072ff);
            color: white;
            border-bottom-right-radius: 4px;
        }
        .chat-message.assistant {
            align-self: flex-start;
            background: rgba(255, 255, 255, 0.1);
            color: #e0e0e0;
            border-bottom-left-radius: 4px;
        }
        .chat-message.typing {
            display: flex;
            gap: 4px;
            padding: 16px 20px;
        }
        .typing-dot {
            width: 8px;
            height: 8px;
            background: #00C6FF;
            border-radius: 50%;
            animation: typingBounce 1.4s infinite ease-in-out;
        }
        .typing-dot:nth-child(1) { animation-delay: 0s; }
        .typing-dot:nth-child(2) { animation-delay: 0.2s; }
        .typing-dot:nth-child(3) { animation-delay: 0.4s; }
        @keyframes typingBounce {
            0%, 80%, 100% { transform: scale(0.7); opacity: 0.5; }
            40% { transform: scale(1); opacity: 1; }
        }
        .chatbot-input-area {
            padding: 15px;
            background: rgba(0, 0, 0, 0.2);
            display: flex;
            gap: 10px;
            border-top: 1px solid rgba(0, 198, 255, 0.2);
        }
        .chatbot-input {
            flex: 1;
            padding: 12px 16px;
            border: 1px solid rgba(0, 198, 255, 0.3);
            border-radius: 25px;
            background: rgba(255, 255, 255, 0.1);
            color: white;
            font-size: 14px;
            outline: none;
            transition: border-color 0.3s;
        }
        .chatbot-input::placeholder {
            color: rgba(255, 255, 255, 0.5);
        }
        .chatbot-input:focus {
            border-color: #00C6FF;
        }
        .chatbot-send {
            width: 45px;
            height: 45px;
            border-radius: 50%;
            background: linear-gradient(135deg, #00C6FF, #0072ff);
            border: none;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: transform 0.2s;
        }
        .chatbot-send:hover {
            transform: scale(1.05);
        }
        .chatbot-send:disabled {
            opacity: 0.5;
            cursor: not-allowed;
        }
        .chatbot-send svg {
            width: 20px;
            height: 20px;
            fill: white;
        }
        @media (max-width: 420px) {
            .chatbot-container {
                width: calc(100vw - 20px);
                right: 10px;
                bottom: 80px;
                height: calc(100vh - 100px);
            }
            .chatbot-toggle {
                right: 15px;
                bottom: 15px;
            }
        }
    </style>
    
    <button class="chatbot-toggle" id="chatbotToggle" aria-label="Open chat support">
        <svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
            <path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm0 14H6l-2 2V4h16v12z"/>
        </svg>
    </button>
    
    <div class="chatbot-container" id="chatbotContainer">
        <div class="chatbot-header">
            <div class="chatbot-header-info">
                <div class="chatbot-avatar">🛡</div>
                <h3>BobSave Support</h3>
            </div>
            <button class="chatbot-close" id="chatbotClose">&times;</button>
        </div>
        <div class="chatbot-messages" id="chatbotMessages">
            <div class="chat-message assistant">
                Hi there! I'm your BobSave assistant. How can I help you today? Ask me about device tracking, subscriptions, billing, or any other questions!
            </div>
        </div>
        <div class="chatbot-input-area">
            <input type="text" class="chatbot-input" id="chatbotInput" placeholder="Type your message..." />
            <button class="chatbot-send" id="chatbotSend" aria-label="Send message">
                <svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                    <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/>
                </svg>
            </button>
        </div>
    </div>
    `;

    const widgetContainer = document.createElement('div');
    widgetContainer.id = 'bobsave-chatbot-widget';
    widgetContainer.innerHTML = chatbotHTML;
    document.body.appendChild(widgetContainer);

    const toggle = document.getElementById('chatbotToggle');
    const container = document.getElementById('chatbotContainer');
    const closeBtn = document.getElementById('chatbotClose');
    const input = document.getElementById('chatbotInput');
    const sendBtn = document.getElementById('chatbotSend');
    const messages = document.getElementById('chatbotMessages');

    let conversationHistory = [];
    let isLoading = false;

    toggle.addEventListener('click', () => {
        container.classList.toggle('open');
        if (container.classList.contains('open')) {
            input.focus();
        }
    });

    closeBtn.addEventListener('click', () => {
        container.classList.remove('open');
    });

    function addMessage(content, role) {
        const msgDiv = document.createElement('div');
        msgDiv.className = `chat-message ${role}`;
        msgDiv.textContent = content;
        messages.appendChild(msgDiv);
        messages.scrollTop = messages.scrollHeight;
    }

    function showTyping() {
        const typingDiv = document.createElement('div');
        typingDiv.className = 'chat-message assistant typing';
        typingDiv.id = 'typingIndicator';
        typingDiv.innerHTML = '<div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div>';
        messages.appendChild(typingDiv);
        messages.scrollTop = messages.scrollHeight;
    }

    function hideTyping() {
        const typing = document.getElementById('typingIndicator');
        if (typing) typing.remove();
    }

    async function sendMessage() {
        const text = input.value.trim();
        if (!text || isLoading) return;

        addMessage(text, 'user');
        conversationHistory.push({ role: 'user', content: text });
        input.value = '';
        isLoading = true;
        sendBtn.disabled = true;
        showTyping();

        try {
            const response = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    message: text,
                    history: conversationHistory.slice(-10)
                })
            });

            const data = await response.json();
            hideTyping();

            if (data.success && data.response) {
                addMessage(data.response, 'assistant');
                conversationHistory.push({ role: 'assistant', content: data.response });
            } else {
                addMessage(data.error || 'Sorry, something went wrong. Please try again.', 'assistant');
            }
        } catch (error) {
            hideTyping();
            addMessage('Connection error. Please check your internet and try again.', 'assistant');
        }

        isLoading = false;
        sendBtn.disabled = false;
    }

    sendBtn.addEventListener('click', sendMessage);
    input.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') sendMessage();
    });
})();
