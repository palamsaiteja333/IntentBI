"""Coordinate the model boundary and the existing deterministic service."""
import re
from .service import Outcome

class QuestionCoordinator:
    def __init__(self,service,interpreter):
        self.service=service
        self.interpreter=interpreter

    def ask(self,question,clarification=None):
        # Only these explicit, application-owned choices may resolve known ambiguous terms.
        options={}
        reason=""
        if isinstance(question,str) and re.search(r"\bspend\b",question,re.I) and not re.search(r"\b(approved|commitments?|payments?|posted|paid)\b",question,re.I):
            options={"approved_order_value":"Approved commitments","posted_payments":"Posted payments"}
            reason="Do you mean approved commitments or payments posted in the period?"
        # Current residence is the only recorded employee location; explicit
        # requests for birthplace/origin must not be silently answered as residence.
        elif isinstance(question,str) and re.search(r"\b(?:birthplace|place of birth|place of origin|country of origin|where\b[^?]*\b(?:born|originally from))\b",question,re.I):
            return Outcome("unsupported","Birthplace or origin is not recorded in this dataset. Current residence is available.",trace={"mode":self.interpreter.mode})
        if clarification is not None and clarification not in options:
            return Outcome("invalid","Invalid clarification. Ask a new question.")
        if options and clarification is None:
            return Outcome("clarify",reason,trace={"mode":self.interpreter.mode,"clarification_options":options})
        model_question=question
        # Normalize only the ordinary standalone location phrasing; leave all
        # other requests to the same bounded business-intent interpreter.
        location_question=re.fullmatch(r"\s*where\s+(?:is|are)\s+(.+?)\s+from[?.!]?\s*",question,re.I) if isinstance(question,str) and len(question)<=2000 else None
        if location_question:
            model_question=f"Where does {location_question.group(1)} live? Current residence only."
        if clarification is not None:
            model_question=question+"\nUser confirmed the intended meaning: "+options[clarification]+"."
        interpretation=self.interpreter.interpret(model_question)
        if interpretation.status!="ok":
            return Outcome(interpretation.status,interpretation.reason,trace={"mode":self.interpreter.mode,"provider":interpretation.evidence})
        args=interpretation.arguments
        # The application's default is not authorization for a different fact.
        if location_question and (args.get("kind")!="lookup" or args.get("attributes") not in (["residence"],["registered_location"])):
            return Outcome("clarify","Please ask for current residence or registered location.",trace={"mode":self.interpreter.mode})
        # Confirming a meaning does not authorize a different metric or attribute.
        if clarification in {"approved_order_value","posted_payments"} and (args.get("kind")!="analyze" or not isinstance(args.get("metrics"),list) or clarification not in args["metrics"]):
            return Outcome("clarify","Please ask for the selected financial measure.",trace={"mode":self.interpreter.mode})
        outcome=self.service.ask(args)
        outcome.trace["provider"]=interpretation.evidence
        outcome.trace["mode"]=self.interpreter.mode
        outcome.trace["tool_arguments"]=args
        if clarification is not None:outcome.trace["confirmed_meaning"]=options[clarification]
        return outcome
