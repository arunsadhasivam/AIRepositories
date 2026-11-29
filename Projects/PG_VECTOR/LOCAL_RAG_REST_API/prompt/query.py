import os
from dotenv import load_dotenv
load_dotenv() 
from typing import TypedDict
from langchain_community.chat_models import ChatOllama
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough
from langchain.retrievers.multi_query import MultiQueryRetriever
from langchain_core.prompts import  PromptTemplate
from langchain_community.embeddings import OllamaEmbeddings
from rag.judge.JudgePipeline import run_judge_pipeline
from rag.vectorstore.DistanceMetric import DistanceMetric
from rag.retriever.config.RetrieverConfig import RetrieverConfig
from rag.retriever import BaseRetriever,VectorStoreRetriever,HybridRetriever,SolrSparseRetriever
from rag.vectorstore.PgVectorStore import PgVectorStore
from rag.guadrail.GuadRail import input_guardrail
from rag.guadrail.GuadRail import output_guardrail
from rag.guadrail.GuadRail import is_input_safe
from rag.guadrail.GuadRail import is_output_safe
from prompt.promptFactory import get_prompt,get_prompt_response
from rag.kvcache.kvContext import getKVStableContext
from prompt.router.graphRouter import GraphBasedRetriever, GraphRouter

from agents.MathClassificationAgent import MathClassificationAgent
import json
import logging
logging.basicConfig(level=logging.INFO)

from langfusetrace.LangfuseTracer import LangfuseTracer 
LANGFUSE_TRACER = LangfuseTracer()

LLM_MODEL = os.getenv('LLM_MODEL', 'mistral:7b-instruct-q2_K')
GUADRAIL_WARNING_MESSAGE=os.getenv('GUADRAIL_WARNING_MESSAGE')
GUADRAIL_TOPIC_CONTENT=os.getenv('GUADRAIL_TOPIC_CONTENT')
TEXT_EMBEDDING_MODEL = os.getenv('TEXT_EMBEDDING_MODEL', 'nomic-embed-text')
COLLECTION_NAME = os.getenv('COLLECTION_NAME', 'default-local-rag')
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = os.getenv('DB_PORT', '5432')
DB_NAME = os.getenv('DB_NAME', 'rag')
DB_SUPERUSER = os.getenv('DB_SUPERUSER', '5432')
DB_SUPERUSER_PWD = os.getenv('DB_SUPERUSER_PWD', '5432')
SOLR_PORT = os.getenv('SOLR_PORT',default=8983)
SOLR_CORE = os.getenv('SOLR_CORE',default='rag_core')

TOP_K = os.getenv('TOP_K',default=5)

ollama_base_url = os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')
context_window = os.getenv('CONTEXT_WINDOW', 8192)
llm = ChatOllama(model=LLM_MODEL,base_url=ollama_base_url,num_ctx=8192, temperature=0.2)
# Get the prompt templates
QUERY_PROMPT, prompt = get_prompt()
answer_prompt = get_prompt_response()
MULTIQUERY_MAX_QUERY_GEN_LIMIT=os.getenv('MULTIQUERY_MAX_QUERY_GEN_LIMIT',2)



def getPgVectorStore(user_role,pwd):
        pg_vector_dsn = f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} user={user_role} password={pwd}"
        pg_vector_admin_dsn = f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} user={DB_SUPERUSER} password={DB_SUPERUSER_PWD}"

        logging.info(f":::::: PG_VECTOR_DB_CONNECTION LAYER > CONNECTION:::::{pg_vector_dsn}")
        #db = get_vector_db(user_role,pwd)
        pgVectorStore = PgVectorStore(
                connection_string=pg_vector_dsn,
                connection_string_admin=pg_vector_admin_dsn,
                collection_name=COLLECTION_NAME,
                dimension=768,   # match your embedding model dimension,
                user_role=user_role,
                enable_rls=True
            )
        return pgVectorStore


# Main function to handle the query process
def query(query,search_type,user_role,pwd):
    logging.info("-----------------------VECTOR DB LAYER > : QUERY BEGIN--------------------------------------")
    """
    handle query and process input prompt using retriever (based on configured hybrid or cosine or other).
    Args:
        query : prompt query
        search_type: hybrid or cosine
        user_role: pg_vector user name
        pwd: pg_vector password
        
    Returns:
        retriever response
    Raise :
        Exception
    """
    try:
        if query:
            # Initialize the language model with the specified model name
            # ── INPUT GUADTRAIL ──
            # input_result = input_guardrail(query, GUADRAIL_TOPIC_CONTENT)
            # if not is_input_safe(input_result, query):
            #  return 'INPUT PROMPT VERIFIER:'+GUADRAIL_WARNING_MESSAGE  # blocked early, never hits ret
            #agent
            MathClassificationAgent.init()
            math_executor = MathClassificationAgent.create_math_agent(llm)
            # Set up the retriever to generate multiple queries using the language model and the query prompt
            logging.info(f'::::: VECTOR DB LAYER > :Query EXECUTION :{query} , search_type:{search_type},user_role={user_role},pwd={pwd}')
            embedding_model = OllamaEmbeddings(model=TEXT_EMBEDDING_MODEL)
            #Step 1: vector store
            pgVectorStore = getPgVectorStore(user_role,pwd)
            vectorRetriever = VectorStoreRetriever(
                vector_store=pgVectorStore,              # your existing Chroma/pgvector db
                embedding_model=embedding_model,  # embedding model instance
                search_type="similarity",
                search_kwargs={"k": 5} 
            )
            response =  configureAndProcessRetriever(query, search_type,  vectorRetriever)
            logging.info("-----------------------VECTOR DB LAYER > :QUERY END--------------------------------------")
            #LANGFUSE_TRACER.trace(name="query-complete", model=LLM_MODEL, input={"query": query, "search_type": search_type}, output={"response": str(response)}) 
            LANGFUSE_TRACER.trace_generation(name="QUERY_METRICS", input={"query": query, "search_type": search_type, "user_role": user_role}, 
                                                                output={"RESPONSE_TOKENS_SIZE": len(str(response))}, 
                                                                input_tokens=len(str(query)),  
                                                                output_tokens=len(str(response)),
                                                                model=TEXT_EMBEDDING_MODEL,
                                                                metadata={"model": TEXT_EMBEDDING_MODEL, "role": user_role})    


            return response
    except Exception as e:
        logging.error(f"'::::: Error processing query: {str(e)}")
        raise


#retriever response handing.
def configureAndProcessRetriever(query,search_type,vectorRetriever):
    """
    configure retriever and get the response.
    Args:
        query : prompt query
        search_type: hybrid or cosine
        vectorRetriever: vector retriever
        
    Returns:
        response
    """
    retriever = None
    hybridRetriever = None
    if search_type==DistanceMetric.HYBRID.value:
        # Build the same hybrid retriever instance for judge evaluation while
        # letting GraphRouter decide which retriever to use for actual search.
        sparseSolrRetriever = SolrSparseRetriever(
            host="localhost",
            port=SOLR_PORT,
            core=SOLR_CORE,
            collection_id=None
        )
        config = RetrieverConfig()
        config.vector_weight = 0.7   # 70% semantic search
        config.sparse_weight = 0.3   # 30% keyword search
        config.top_k = TOP_K
        hybridRetriever = HybridRetriever(vectorRetriever, sparseSolrRetriever, config)
        graph_router = GraphRouter(
            llm=llm,
            query_prompt=QUERY_PROMPT,
            prompt=prompt,
            solr_port=SOLR_PORT,
            solr_core=SOLR_CORE,
            top_k=TOP_K
        )
        retriever, hybridRetriever = GraphBasedRetriever(query=query, search_type= search_type,vector_retriever=vectorRetriever,
                                           llm=llm,query_prompt=QUERY_PROMPT,prompt=prompt)
        LANGFUSE_TRACER.trace(name="retriever-setup", model=LLM_MODEL, input={"query": query, "search_type": search_type}, output={"retriever": str(retriever), "hybridRetriever": str(hybridRetriever)}) 

    else:
        logging.info(':::::: RETRIEVER LAYER > :COSINE SIMILARITY SEARCH :::::')
        retriever = MultiQueryRetriever.from_llm(
            vectorRetriever.as_langchain_retriever(),
            llm,
            prompt=QUERY_PROMPT
        )
         
    # memory issues , i run with gpu
    # response ,output_result,retrieved_docs = getRetrieverAndGuadRailResponse(retriever,query)
    # if output_result is not None and not is_output_safe(output_result, response):
    #     return 'OUTPUT :'+GUADRAIL_WARNING_MESSAGE
    # response =  getJudgeResponse(retriever,hybridRetriever,query,response,llm,retrieved_docs)
    response = getRetreiverResponseWithoutJudge(retriever,query)
    logging.info(f':::::: RETRIEVER LAYER > : RESPONSE AFTER VECTOR SEARCH :::::{len(response)}')
    LANGFUSE_TRACER.trace(name="RETRIEVER_RESPONSE_METRICS", model=LLM_MODEL, input={"query": query, "search_type": search_type}, output={"response": str(response)})

    return response


# Define the retriever function
def getRetreiverResponseWithoutJudge(retriever, query):
    """
    Process the retriever response.
    Args:
        retriever: LangChain retriever instance
        query: Search query string

    Returns:
        response (str), docs_out (list of JSON-safe dicts)
    """
    # Wrap everything so errors are logged before being re-raised
    try:
        # Log the start of the retrieval
        logging.info(':::::: RETRIEVER LAYER > RESPONSE BEGIN WITHOUT JUDGE :::::')

        # Fetch the matching documents from the vector store
        retrieved_docs = retriever.invoke(query)

        # Log how many documents were retrieved
        logging.info(':::::: RETRIEVER LAYER > RETRIEVED_DOCS COUNT: %s', len(retrieved_docs))

        # Return early with a clear message when nothing was found, so the LLM is not called with an empty context
        if not retrieved_docs:
            # Log the empty result
            logging.warning(':::::: RETRIEVER LAYER > NO DOCUMENTS FOUND')
            # Return a friendly message and an empty docs list
            return "No relevant documents found.", []

        # Keep only the top 5 documents
        limited_docs = retrieved_docs[:5]

        # Build the context: up to 300 words from each document (was 5 words, which caused the junk output)
        context = "\n\n".join(
            # Take the first 300 words of the document and join them back into text
            " ".join(doc.page_content.split()[:300])
            # Loop over the top 5 documents
            for doc in limited_docs
        )

        # Log the context size so you can confirm the model gets enough text
        logging.info(':::::: RETRIEVER LAYER > CONTEXT WORDS: %s', len(context.split()))

        # Build the chain: prompt -> model -> plain string output
        rag_chain = (
            # Fill the prompt with context and question
            answer_prompt
            # Send the filled prompt to the Ollama model
            | llm
            # Convert the model output to a string
            | StrOutputParser()
        )

        # Run the chain with the context and the user question
        response = rag_chain.invoke({"context": context, "question": query})

        # Convert each Document to a plain dict so jsonify and st.json never fail
        docs_out = [
            # Keep the text and the metadata of each document
            {"content": doc.page_content, "metadata": doc.metadata}
            # Loop over all retrieved documents
            for doc in retrieved_docs
        ]

    # Catch any error from retrieval or generation
    except Exception as e:
        # Log the full stack trace
        logging.exception(':::::: RETRIEVER LAYER > ERROR IN RETRIEVER RESPONSE ::::: %s', e)
        # Re-raise so the caller can handle it
        raise

    # Return the answer and the JSON-safe documents
    return response, docs_out
    
def getRetrieverAndGuadRailResponse(retriever,query):
    """
    Process the retriever response and guadtrail response.
    Args:
        retriever: LangChain retriever instance
        query: Search query string
        
    Returns:
        tuple: (response, output_result)
    """
    logging.info(':::::: GUARDRAIL LAYER > :GUARDRAIL RAIL BEGIN :::::')
    #prompt = langfuse.get_prompt("math_prompt")
    #math_prompt_template = langfuse.get_prompt("math_prompt",  label="latest")
    #logging.info(f'::::: MATH TEMPLATE :::::::math_prompt_template:{math_prompt_template}')
    # GET RETRIEVER     
    classifier_prompt = PromptTemplate(
        input_variables=["query"],
        template="""Analyze this query and determine if it requires mathematical calculation.
        Query: {query}
        Respond with a JSON object with a single field "REQUIRESMATH" set to true if the query needs mathematical calculation, 
        or false if it's a general knowledge or information retrieval question.
        JSON response:"""
    )
    classifier_chain = (
            classifier_prompt 
            | llm 
            | StrOutputParser()
    )
    # Define the processing chain to retrieve context, generate the answer, and parse the output
    #langfuse.trace(name="math-prompt", input={"query": query})
    classification_response = classifier_chain.invoke(query)
    # Parse JSON response properly
    requires_math = False  # default to false if parsing fails or field is missing
    try:
        if is_valid_json(classification_response.strip()):
            classification_result = json.loads(classification_response.strip())
            requires_math = classification_result.get("REQUIRESMATH", False)
            logging.warning(f"::::: GUARDRAIL LAYER > :JSON response missing 'REQUIRESMATH' field, defaulting to false: {classification_response}")
        else:
            requires_math = False
    except json.JSONDecodeError:
        # Fallback: check for boolean keywords
        logging.warning(f"::::: Failed to parse JSON, using fallback: {classification_response}")

    output_result = None  # add this    
    if requires_math:
        logging.debug('::::: TOOL CALL LAYER >:LOCAL PYTHON MATH FUNCTION:::::::::::')
        response = MathClassificationAgent.math(query)
        retrieved_docs = []  # add this
    else:
        logging.debug('::::: TOOL CALL LAYER > :OLLAMA RAG GENERATION:::::::::::::::')    
        #chunk order stabilization - Deterministic Chunk Ordering for KV Cache Prefix Stability
        # similar to sort A-z alphabets in array based on alphabet value (a-0 ,z -26)
        # Same chunk content → same hash → same sort position → every time, guaranteed.
        retrieved_docs = retriever.invoke(query) #VECTORIZE internally (only operation need vector)
        # sort chunks deterministically — same docs always same order → stable prefix → KV cache hit
        # kvStable context requires more memory always 7gb vram
        #stable_context = getKVStableContext(retrieved_docs)
        # join chunk content into single context string
        context = "\n\n".join([doc.page_content for doc in retrieved_docs])
        rag_chain = (
            #{"context": RunnablePassthrough(), "question": RunnablePassthrough()}
            prompt
            | llm
            | StrOutputParser()
        )
        response = rag_chain.invoke({"context": context, "question": query})
        # ── OUTPUT GUADTRAIL guadtrail handler ──
        retrieved_context_text = " ".join([doc.page_content for doc in retrieved_docs])

        # as guadrail takes time - gpu VRAM usage didn't recover within timeout commented.
        #output_result = output_guardrail(query, retrieved_context_text, response)
    logging.debug(f'::::: GUARDRAIL LAYER > :GUADRAIL RESPONSE:::::::::::::::')    
    return response,output_result,retrieved_docs

def is_valid_json(text):
    try:
        json.loads(text)
        return True
    except json.JSONDecodeError:
        return False


def getJudgeResponse(retriever,hybridRetriever,query,response,llm,retrieved_docs):
    # Step 2 — Retrieve docs separately for judge context
    try:
        logging.info(':::::: JUDGE LAYER >:JUDGE RESPONSE BEGIN :::::')
        #docs = retriever.invoke(query)
        # Step 3 — Run judge pipeline
        judge_result = run_judge_pipeline(
            query=query,
            answer=response,
            context_chunks=[doc.page_content for doc in retrieved_docs],
            primary_retriever=hybridRetriever,
            llm=llm
        )
        # Step 4 — Act on judge result
        if judge_result["status"] == "blocked":
            logging.warning(f"::::: JUDGE LAYER > :JUDGE BLOCKED RESPONSE: {judge_result['reason']}")
            response = "I could not generate a reliable answer for this query."
        elif judge_result["status"] == "low_confidence":
            logging.warning(f"::::: JUDGE LAYER > :JUDGE LOW CONFIDENCE: {judge_result['scores']}")
            response = judge_result["answer"]   # return answer but logged as low confidence
        else:
            logging.debug(f"::::: JUDGE LAYER >:JUDGE PASSED: {judge_result['scores']}")
            response = judge_result["answer"]   # use judge-approved answer
        
        logging.warning(f"::::: JUDGE LAYER > :JUDGE ACCEPTED RESPONSE: {response}")
        return response
    except Exception as e:
        logging.error(f"::::: Error processing query: {str(e)}", exc_info=True)  # ← add exc_info=True
        raise 

