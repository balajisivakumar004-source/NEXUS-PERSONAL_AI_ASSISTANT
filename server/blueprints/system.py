"""
System Configuration and Brain Intelligence Blueprint (Phase 2, Step 2.5B Remediation).
Encapsulates Brain model configuration and settings endpoints (2 URL rules).
Restored verbatim from authoritative pre-stage baseline server.py.pre.
"""

import os
from flask import Blueprint, request, jsonify

system_bp = Blueprint('system', __name__)

ENV_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', '..', '.env')
)

__all__ = [
    'system_bp',
    'get_brain_config',
    'update_brain_config',
]


@system_bp.route(

    '/api/brain/config',

    methods=['GET']

)

def get_brain_config():



    # IMPORTANT:

    # Never send API secret values to the frontend.



    return jsonify({



        "geminiConfigured":

            bool(

                os.environ.get(

                    "GEMINI_API_KEY",

                    ""

                )

            ),



        "tavilyConfigured":

            bool(

                os.environ.get(

                    "TAVILY_API_KEY",

                    ""

                )

            ),



        "ollamaHost":

            os.environ.get(

                "OLLAMA_HOST",

                "localhost"

            ),



        "ollamaPort":

            int(

                os.environ.get(

                    "OLLAMA_PORT",

                    11434

                )

            ),



        "ollamaModel":

            os.environ.get(

                "OLLAMA_MODEL",

                "qwen3:4b"

            ),



        "llmProvider":

            os.environ.get(

                "LLM_PROVIDER",

                "gemini"

                if os.environ.get(

                    "GEMINI_API_KEY"

                )

                else "local"

            ),



        "ollamaOnline":

            True

    })





# ---------------------------------------------------------

# UPDATE BRAIN CONFIG

# ---------------------------------------------------------



@system_bp.route(

    '/api/brain/config',

    methods=['POST']

)

def update_brain_config():



    if os.environ.get("NEXUS_TEST_MODE") == "1":

        return jsonify({

            "success": False,

            "error": "Configuration mutation via /api/brain/config is disabled in NEXUS_TEST_MODE=1."

        }), 403



    try:



        data = request.json or {}





        gemini_api_key = data.get(

            "geminiApiKey"

        )



        tavily_api_key = data.get(

            "tavilyApiKey"

        )



        ollama_model = data.get(

            "ollamaModel"

        )



        llm_provider = data.get(

            "llmProvider"

        )





        env_content = ""





        if os.path.exists(ENV_PATH):



            with open(

                ENV_PATH,

                'r',

                encoding='utf-8'

            ) as f:



                env_content = f.read()





        if gemini_api_key is not None:



            os.environ[

                "GEMINI_API_KEY"

            ] = gemini_api_key





            if "GEMINI_API_KEY=" in env_content:



                import re



                env_content = re.sub(

                    r'GEMINI_API_KEY=.*',

                    f'GEMINI_API_KEY={gemini_api_key}',

                    env_content

                )



            else:



                env_content += (

                    f"\nGEMINI_API_KEY={gemini_api_key}"

                )





        if tavily_api_key is not None:



            os.environ[

                "TAVILY_API_KEY"

            ] = tavily_api_key





            if "TAVILY_API_KEY=" in env_content:



                import re



                env_content = re.sub(

                    r'TAVILY_API_KEY=.*',

                    f'TAVILY_API_KEY={tavily_api_key}',

                    env_content

                )



            else:



                env_content += (

                    f"\nTAVILY_API_KEY={tavily_api_key}"

                )





        if ollama_model is not None:



            os.environ[

                "OLLAMA_MODEL"

            ] = ollama_model





            if "OLLAMA_MODEL=" in env_content:



                import re



                env_content = re.sub(

                    r'OLLAMA_MODEL=.*',

                    f'OLLAMA_MODEL={ollama_model}',

                    env_content

                )



            else:



                env_content += (

                    f"\nOLLAMA_MODEL={ollama_model}"

                )





        if llm_provider is not None:



            os.environ[

                "LLM_PROVIDER"

            ] = llm_provider





            if "LLM_PROVIDER=" in env_content:



                import re



                env_content = re.sub(

                    r'LLM_PROVIDER=.*',

                    f'LLM_PROVIDER={llm_provider}',

                    env_content

                )



            else:



                env_content += (

                    f"\nLLM_PROVIDER={llm_provider}"

                )





        with open(

            ENV_PATH,

            'w',

            encoding='utf-8'

        ) as f:



            f.write(env_content)





        return jsonify({



            "success":

                True,



            "message":

                "AI Brain & Gemini / Tavily API settings updated successfully."

        })





    except Exception as e:



        return jsonify({



            "success":

                False,



            "error":

                str(e)

        }), 500
