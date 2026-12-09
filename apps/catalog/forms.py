from django import forms

from .models import Review


class ReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(coerce=int, choices=[(5, "5 - Excellent"), (4, "4 - Very good"), (3, "3 - Good"),
                                                         (2, "2 - Fair"), (1, "1 - Poor")])

    class Meta:
        model = Review
        fields = ["rating", "title", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}
